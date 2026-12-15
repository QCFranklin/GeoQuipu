<script lang="ts">
	import { browser } from '$app/environment';
	import { createQuery } from '@tanstack/svelte-query';
	import { onMount, type Component, type ComponentProps } from 'svelte';
	import { createGeoQuipuClient, formatApiErrorMessage } from '$lib/api/query-client';
	import type { GeoLevel } from '$lib/api/types';
	import { decodeArrowIpc } from '$lib/arrow/decoder';
	import { buildChoroplethScale } from '$lib/color/scales';
	import HomeBottomDock from '$lib/components/home/HomeBottomDock.svelte';
	import HomeRankingCard from '$lib/components/home/HomeRankingCard.svelte';
	import HomeTopHierarchyBar from '$lib/components/home/HomeTopHierarchyBar.svelte';
	import type GeoMapType from '$lib/components/map/GeoMap.svelte';
	import MapSkeleton from '$lib/components/map/MapSkeleton.svelte';
	import QuipuBotMapOverlay from '$lib/components/quipubot/QuipuBotMapOverlay.svelte';
	import TerritoryHeroModal from '$lib/components/territory/TerritoryHeroModal.svelte';
	import { formatGeoLevelLabel } from '$lib/format';
	import { buildHomeBottomSummary, buildHomeMapRecords } from '$lib/home/home-records';
	import type { HomeMapSyncPatch, VisualSchemaResult } from '$lib/sse/quipubot-actions';
	import { appUiState } from '$lib/state/url-state.svelte';
	import {
		computeHomeDoubleClickPatch,
		computeHomeScopeTransition,
		type HomeHierarchyStatePatch
	} from '$lib/home/home-hierarchy';
	import {
		isSubdistritalLevel,
		resolveLevelTransition,
		type DoubleClickActionMode
	} from '$lib/territory/hierarchy';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	const api = createGeoQuipuClient();

	let GeoMapComponent = $state<Component<ComponentProps<typeof GeoMapType>> | null>(null);
	let homeDataset = $state<'censo_2025' | 'censo_2017'>('censo_2025');
	let homeMetric = $state<string>('agg_pob_censada');
	let homeLevel = $state<GeoLevel>('departamento');
	let homeCompare = $state<string | null>(null);
	let homeParentGeoId = $state<string | null>(null);
	let homeFocusGeoId = $state<string | null>(null);
	let homeIsolatedGeoId = $state<string | null>(null);
	let homeFilterPrefix = $state<string | null>(null);
	let homeFocusBbox = $state<readonly [number, number, number, number] | null>(null);
	let homeFocusCenter = $state<readonly [number, number] | null>(null);
	let homeFocusContext = $state<HomeMapSyncPatch['focusContext']>(null);
	let homeLabelPoints = $state<Record<string, readonly [number, number]> | null>(null);
	let homeTerritoryCounts = $state<HomeMapSyncPatch['territoryCounts']>(null);
	let homeUnitOverride = $state<string | null>(null);
	let homeCameraOverride = $state<{ center: [number, number]; zoom: number } | null>(null);
	let hasActiveQuery = $state(false);
	let botSchema = $state<VisualSchemaResult | null>(null);
	let botHeadline = $state<string | null>(null);
	let activeQueryLabel = $state<string | null>(null);
	let chartCollapsed = $state(false);
	let dockCollapsed = $state(false);
	let heroGeoId = $state<string | null>(null);
	let dblClickMode = $state<DoubleClickActionMode>('drill');
	let homeIsPaisScope = $state(false);

	const HOME_STARTER_PROMPTS = [
		'Electricidad en Juliaca',
		'Población de Cusco',
		'Agua en distritos de Puno',
		'Internet en Miraflores, Lima'
	] as const;

	onMount(async () => {
		const mod = await import('$lib/components/map/GeoMap.svelte');
		GeoMapComponent = mod.default;
	});

	let activeScopeTarget = $derived(homeIsolatedGeoId ?? homeParentGeoId);
	const homeScopeProfileQuery = createQuery(() => ({
		queryKey: ['home-scope-profile', homeDataset, activeScopeTarget],
		enabled: browser && Boolean(activeScopeTarget && activeScopeTarget !== 'pais:PER'),
		queryFn: () => api.getTerritoryProfile(activeScopeTarget as string, homeDataset),
		staleTime: 300_000
	}));

	const homeIndicatorQuery = createQuery(() => ({
		queryKey: ['home-indicator-arrow', homeDataset, homeMetric, homeLevel, homeParentGeoId],
		enabled:
			browser &&
			hasActiveQuery &&
			!homeCompare &&
			homeMetric !== 'agg_hogares_sobre_pob' &&
			(homeLevel !== 'departamento' || !homeMetric.startsWith('agg_')) &&
			!isSubdistritalLevel(homeLevel),
		queryFn: async () => {
			const safeLevel: GeoLevel = homeLevel === 'pais' ? 'departamento' : homeLevel;
			const buffer = await api.queryIndicatorArrow({
				dataset_id: homeDataset,
				metric_id: homeMetric,
				geo_level: safeLevel,
				parent_geo_id: safeLevel === 'departamento' ? null : homeParentGeoId,
				methods: ['wilson_ci'],
				mode: 'auto'
			});
			return decodeArrowIpc(buffer);
		}
	}));

	const homeCompareQuery = createQuery(() => ({
		queryKey: ['home-compare-arrow', homeDataset, homeCompare, homeMetric, homeLevel, homeParentGeoId],
		enabled:
			browser &&
			hasActiveQuery &&
			Boolean(homeCompare) &&
			!homeMetric.startsWith('agg_') &&
			!isSubdistritalLevel(homeLevel),
		queryFn: async () => {
			const safeLevel: 'departamento' | 'provincia' | 'distrito' =
				homeLevel === 'departamento' || homeLevel === 'provincia' || homeLevel === 'distrito'
					? homeLevel
					: 'departamento';
			const buffer = await api.queryIntercensalArrow({
				metric_canonical_id: homeMetric,
				dataset_a: homeDataset,
				dataset_b: homeCompare ?? 'censo_2025',
				geo_level: safeLevel,
				parent_geo_id: safeLevel === 'departamento' ? null : homeParentGeoId,
				mode: 'fronteras_constantes'
			});
			return decodeArrowIpc(buffer);
		}
	}));

	let homeMetricMeta = $derived(data.metrics.find((m) => m.metric_id === homeMetric) ?? null);
	let homeTopicTitle = $derived.by(() => {
		if (!hasActiveQuery) return '';
		if (homeMetric === 'agg_pob_censada') return 'Población censada';
		return homeMetricMeta?.nombre_corto ?? homeMetricMeta?.nombre ?? homeMetric;
	});
	let homeUnit = $derived.by(() => {
		if (homeCompare) return 'pp';
		if (homeUnitOverride) return homeUnitOverride;
		if (homeMetric.startsWith('agg_')) return 'count';
		return homeMetricMeta?.unit ?? 'percent';
	});
	let nationalActiveTotalPop = $derived(
		(homeDataset === 'censo_2017'
			? data.totalsByDataset.censo_2017?.pob_censada
			: data.totalsByDataset.censo_2025?.pob_censada) ?? null
	);

	let homeMapRecords = $derived(
		buildHomeMapRecords({
			hasActiveQuery,
			homeDataset,
			homeMetric,
			homeLevel,
			homeUnit,
			homeTopicTitle,
			homeCompare,
			homeParentGeoId,
			homeFocusGeoId,
			homeIsolatedGeoId,
			homeFocusCenter,
			homeFocusContext,
			homeLabelPoints,
			botSchema,
			dptoRowsByDataset: data.dptoRowsByDataset,
			nationalActiveTotalPop,
			compareRows: homeCompareQuery.data?.rows ?? null,
			indicatorRows: homeIndicatorQuery.data?.rows ?? null,
			mosaicRows: null
		})
	);

	let expectedGeoPrefix = $derived(
		homeLevel === 'distrito' ? 'dist:' : homeLevel === 'provincia' ? 'prov:' : 'dpto:'
	);
	let isolatedGeoIds = $derived.by((): string[] | null => {
		if (!hasActiveQuery) return null;
		if (homeIsolatedGeoId) return [homeIsolatedGeoId];
		if (homeFilterPrefix) return null;
		if (homeParentGeoId) {
			const matching = homeMapRecords
				.filter((r) => r.geo_id.startsWith(expectedGeoPrefix))
				.map((r) => r.geo_id);
			return matching.length > 0 ? matching : null;
		}
		return null;
	});
	let isolatedPrefix = $derived(hasActiveQuery && !homeIsolatedGeoId ? homeFilterPrefix : null);
	let homeMapScale = $derived(
		hasActiveQuery
			? buildChoroplethScale(
					homeMapRecords.map((r) => (r.suppressed ? null : r.value)),
					{ method: 'quantiles', nClasses: 5, palette: homeCompare ? 'rdbu' : 'viridis' }
				)
			: null
	);
	let homePmtilesFile = $derived(homeCompare ? 'harm_2017_2025.pmtiles' : `${homeDataset}.pmtiles`);
	let activeHomeError = $derived(
		homeCompareQuery.error ?? homeIndicatorQuery.error ?? null
	);
	let isSingleFocus = $derived(
		hasActiveQuery &&
			(botSchema?.scope_type === 'single' || Boolean(homeIsolatedGeoId) || homeMapRecords.length === 1)
	);
	let bottomSummary = $derived(
		buildHomeBottomSummary({
			hasActiveQuery,
			isSingleFocus,
			homeCompare,
			homeDataset,
			homeMetric,
			homeLevel,
			homeUnit,
			homeFocusContext,
			homeTerritoryCounts,
			homeMapRecords,
			botSchema
		})
	);

	function handleHomeMapSync(patch: HomeMapSyncPatch): void {
		hasActiveQuery = true;
		chartCollapsed = false;
		dockCollapsed = false;
		homeCameraOverride = null;
		if (patch.dataset === 'censo_2017' || patch.dataset === 'censo_2025') {
			homeDataset = patch.dataset;
		}
		homeCompare = patch.compare ?? null;
		if (patch.metric) homeMetric = patch.metric;
		homeUnitOverride = patch.unit ?? null;
		homeIsPaisScope = patch.level === 'pais';
		if (patch.level && patch.level !== 'pais') homeLevel = patch.level;
		else if (patch.level === 'pais') homeLevel = 'departamento';
		if (patch.geo !== undefined) homeParentGeoId = patch.geo;
		if (patch.isolatedGeoId !== undefined) homeIsolatedGeoId = patch.isolatedGeoId;
		if (patch.filterPrefix !== undefined) homeFilterPrefix = patch.filterPrefix;
		if (patch.focusGeoId !== undefined) {
			homeFocusGeoId = patch.focusGeoId;
			if (patch.focusGeoId) appUiState.setSelection([patch.focusGeoId]);
			else appUiState.clearSelection();
		}
		if (patch.focusBbox !== undefined) homeFocusBbox = patch.focusBbox;
		if (patch.focusCenter !== undefined) homeFocusCenter = patch.focusCenter;
		if (patch.focusContext !== undefined) homeFocusContext = patch.focusContext;
		if (patch.labelPoints !== undefined) homeLabelPoints = patch.labelPoints;
		if (patch.territoryCounts !== undefined) homeTerritoryCounts = patch.territoryCounts;
		if (patch.metricLabel) {
			const yr = homeCompare ? '2017 ↔ 2025' : homeDataset === 'censo_2025' ? 'Censo 2025' : 'Censo 2017';
			activeQueryLabel = `${patch.metricLabel} · ${yr}`;
		}
	}

	function applyHierarchyStatePatch(patch: HomeHierarchyStatePatch): void {
		homeIsPaisScope = patch.homeIsPaisScope;
		homeLevel = patch.homeLevel;
		homeParentGeoId = patch.homeParentGeoId;
		homeIsolatedGeoId = patch.homeIsolatedGeoId;
		homeFilterPrefix = patch.homeFilterPrefix;
		homeFocusGeoId = patch.homeFocusGeoId;
		homeFocusBbox = patch.homeFocusBbox;
		homeFocusCenter = patch.homeFocusCenter;
		homeFocusContext = patch.homeFocusContext;
		homeLabelPoints = patch.homeLabelPoints;
		homeTerritoryCounts = patch.homeTerritoryCounts;
		homeCameraOverride = patch.homeCameraOverride;
		activeQueryLabel = patch.activeQueryLabel;
		if (patch.selectedGeoIds.length > 0) appUiState.setSelection(patch.selectedGeoIds);
		else appUiState.clearSelection();
		if (patch.openHeroGeoId) heroGeoId = patch.openHeroGeoId;
	}

	async function applyHomeHierarchyScope(
		targetGeoId: string | null,
		targetLevel: GeoLevel
	): Promise<void> {
		hasActiveQuery = true;
		chartCollapsed = false;
		dockCollapsed = false;
		botSchema = null;
		try {
			const nextPatch = await computeHomeScopeTransition({
				api,
				targetGeoId,
				targetLevel,
				datasetId: homeDataset,
				topicTitle: homeTopicTitle
			});
			applyHierarchyStatePatch(nextPatch);
		} catch {
			homeIsPaisScope = targetLevel === 'pais';
			homeLevel = targetLevel === 'pais' ? 'departamento' : targetLevel;
			homeParentGeoId = targetGeoId;
			homeIsolatedGeoId = null;
		}
	}

	async function handleHomeMapDoubleClick(gid: string): Promise<void> {
		if (dblClickMode === 'modal') {
			heroGeoId = gid;
			return;
		}
		hasActiveQuery = true;
		chartCollapsed = false;
		dockCollapsed = false;
		botSchema = null;
		try {
			const nextPatch = await computeHomeDoubleClickPatch({
				api,
				clickedGeoId: gid,
				datasetId: homeDataset,
				topicTitle: homeTopicTitle
			});
			applyHierarchyStatePatch(nextPatch);
		} catch {
			heroGeoId = gid;
		}
	}

	function handleSelectHierarchyLevel(targetLevel: GeoLevel): void {
		const { level, geo } = resolveLevelTransition(targetLevel, activeScopeTarget ?? null);
		void applyHomeHierarchyScope(geo, level);
	}

	function resetHomeMapView(): void {
		hasActiveQuery = false;
		homeIsPaisScope = false;
		homeDataset = 'censo_2025';
		homeMetric = 'agg_pob_censada';
		homeLevel = 'departamento';
		homeCompare = null;
		homeParentGeoId = null;
		homeFocusGeoId = null;
		homeIsolatedGeoId = null;
		homeFilterPrefix = null;
		homeFocusBbox = null;
		homeFocusCenter = null;
		homeFocusContext = null;
		homeLabelPoints = null;
		homeTerritoryCounts = null;
		homeUnitOverride = null;
		botSchema = null;
		botHeadline = null;
		activeQueryLabel = null;
		chartCollapsed = false;
		dockCollapsed = false;
		heroGeoId = null;
		homeCameraOverride = { center: [-74.85, -9.2], zoom: 4.65 };
		appUiState.clearSelection();
	}
</script>

<svelte:head>
	<title>GeoQuipu — Mapa del Perú y QuipuBot (INEI)</title>
	<meta
		name="description"
		content="Pregunta en lenguaje natural sobre los censos del Perú y explora los resultados y gráficas directamente en el mapa."
	/>
</svelte:head>

<section aria-label="Mapa interactivo del Perú y QuipuBot" class="relative w-full bg-[#f4f7f8]">
	<h1 class="sr-only">GeoQuipu — Consulta censal del Perú sobre el mapa</h1>
	<div class="relative h-[calc(100vh-58px)] min-h-[600px] w-full">
		{#if GeoMapComponent}
			{@const MapCanvas = GeoMapComponent}
			<MapCanvas
				pmtilesFile={homePmtilesFile}
				geoLevel={homeLevel}
				records={homeMapRecords}
				scale={homeMapScale}
				unit={homeUnit}
				valueLabel={homeTopicTitle}
				selectedGeoIds={appUiState.selectedGeoIds}
				hoveredGeoId={appUiState.hoveredGeoId}
				focusGeoId={homeFocusGeoId}
				{isolatedGeoIds}
				{isolatedPrefix}
				focusBbox={homeFocusBbox}
				cameraView={homeCameraOverride}
				cleanStyle={true}
				showLabels={true}
				heightClass="h-full border-0 rounded-none"
				ariaLabel="Mapa interactivo del Perú con datos al pasar el mouse"
				doubleClickHint={dblClickMode === 'drill'
					? 'Doble clic para profundizar al siguiente nivel territorial'
					: 'Doble clic para ver ficha del territorio'}
				onSelectGeo={(gid, multi) => appUiState.toggleGeoSelection(gid, multi)}
				onDoubleClickGeo={(gid) => void handleHomeMapDoubleClick(gid)}
				onHoverGeo={(gid) => (appUiState.hoveredGeoId = gid)}
			/>
		{:else}
			<div class="h-full w-full">
				<MapSkeleton label="Cargando mapa del Perú…" />
			</div>
		{/if}

		{#if hasActiveQuery}
			<HomeTopHierarchyBar
				titleLabel={activeQueryLabel ??
					botSchema?.title ??
					`${homeTopicTitle} · ${formatGeoLevelLabel(homeIsPaisScope ? 'pais' : homeLevel)}`}
				currentLevel={homeIsPaisScope ? 'pais' : homeLevel}
				scopeGeoId={activeScopeTarget ?? null}
				scopeTerritory={homeScopeProfileQuery.data?.territory ?? null}
				ancestors={homeScopeProfileQuery.data?.ancestors ?? []}
				{dblClickMode}
				onReset={resetHomeMapView}
				onSelectLevel={handleSelectHierarchyLevel}
				onSelectScopeGeo={(gid, lvl) => void applyHomeHierarchyScope(gid, lvl)}
				onChangeDblClickMode={(m) => (dblClickMode = m)}
			/>
		{/if}

		{#if !isSingleFocus && hasActiveQuery && botSchema && botSchema.rows.length > 1}
			<HomeRankingCard
				{botSchema}
				{activeQueryLabel}
				{homeTopicTitle}
				{botHeadline}
				{homeUnit}
				{homeMapScale}
				recordsCount={homeMapRecords.length}
				collapsed={chartCollapsed}
				onToggleCollapse={() => (chartCollapsed = !chartCollapsed)}
				onFocusGeo={(gid) => (homeFocusGeoId = gid)}
				onReset={resetHomeMapView}
			/>
		{/if}

		{#if activeHomeError}
			<div
				role="alert"
				class="pointer-events-auto absolute top-28 left-1/2 z-20 -translate-x-1/2 rounded-lg border border-rose-200 bg-white/95 px-3 py-1.5 text-xs text-rose-900 shadow"
			>
				{formatApiErrorMessage(activeHomeError)}
			</div>
		{/if}

		<div class="pointer-events-none absolute inset-x-3 bottom-3 z-20 flex flex-col items-center gap-2">
			{#if hasActiveQuery && (bottomSummary || botHeadline)}
				<HomeBottomDock
					{bottomSummary}
					{activeQueryLabel}
					{homeTopicTitle}
					{botHeadline}
					heroTargetGeoId={homeIsolatedGeoId ?? homeFocusGeoId}
					collapsed={dockCollapsed}
					onToggleCollapse={() => (dockCollapsed = !dockCollapsed)}
					onOpenHero={(gid) => (heroGeoId = gid)}
					onReset={resetHomeMapView}
				/>
			{/if}

			<QuipuBotMapOverlay
				datasetId={homeDataset}
				activeGeoId={appUiState.selectedGeoIds[0] ?? null}
				{hasActiveQuery}
				starterPrompts={HOME_STARTER_PROMPTS}
				onMapSync={handleHomeMapSync}
				onSchemaChange={(schema) => (botSchema = schema)}
				onHeadline={(text) => (botHeadline = text)}
			/>
		</div>
	</div>

	{#if heroGeoId}
		<TerritoryHeroModal
			geoId={heroGeoId}
			initialDatasetId={homeDataset}
			focusBbox={homeFocusBbox}
			onExploreScope={(gid, lvl) => void applyHomeHierarchyScope(gid, lvl)}
			onClose={() => (heroGeoId = null)}
		/>
	{/if}
</section>
