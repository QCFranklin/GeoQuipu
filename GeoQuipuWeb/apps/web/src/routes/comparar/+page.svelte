<script lang="ts">
	import { page } from '$app/state';
	import { createQuery } from '@tanstack/svelte-query';
	import { createGeoQuipuClient } from '$lib/api/query-client';
	import type { GeoLevel, TerritoryMatch } from '$lib/api/types';
	import { decodeArrowIpc } from '$lib/arrow/decoder';
	import { buildChoroplethScale } from '$lib/color/scales';
	import {
		buildCompareBarData,
		buildCompareProvenance,
		buildCompareSummary,
		buildCompareTableRows,
		buildComparedRows,
		buildTerritoryNameLookup,
		canonicalTerritoryGeoId,
		resolveComparePmtiles,
		resolveCompareScopePrefix,
		toCompareMapRecords
	} from '$lib/comparar/intercensal-helpers';
	import UPlotChart from '$lib/components/charts/UPlotChart.svelte';
	import CompareFocusedBanner from '$lib/components/comparar/CompareFocusedBanner.svelte';
	import CompareStatusNotices from '$lib/components/comparar/CompareStatusNotices.svelte';
	import CompareSummaryCards from '$lib/components/comparar/CompareSummaryCards.svelte';
	import CompareBar, { type CompareViewMode } from '$lib/components/controls/CompareBar.svelte';
	import GeoMap from '$lib/components/map/GeoMap.svelte';
	import MapHierarchyBar from '$lib/components/map/MapHierarchyBar.svelte';
	import type { MapCameraView } from '$lib/components/map/map-labels';
	import MapLegend from '$lib/components/map/MapLegend.svelte';
	import GeoTable from '$lib/components/table/GeoTable.svelte';
	import TerritoryHeroModal from '$lib/components/territory/TerritoryHeroModal.svelte';
	import ProvenanceBadge from '$lib/components/ui/ProvenanceBadge.svelte';
	import { extractScopeBbox } from '$lib/explorador/explorer-helpers';
	import { formatDecimal, formatGeoLevelLabel, formatIneiCount, formatPercent } from '$lib/format';
	import { loadAggregateParquetViaMosaic } from '$lib/mosaic/coordinator';
	import {
		applyUrlPatch,
		appUiState,
		parseUrlParams,
		type CrosswalkMode
	} from '$lib/state/url-state.svelte';
	import {
		buildRouteDrillPatch,
		isSubdistritalLevel,
		resolveLevelTransition,
		type DoubleClickActionMode
	} from '$lib/territory/hierarchy';

	const api = createGeoQuipuClient();

	let urlParams = $derived(parseUrlParams(page.url.searchParams, page.url.pathname));
	let datasetA = $state('censo_2017');
	let datasetB = $state('censo_2025');
	let reversedDirection = $state(false);
	let rawUrlLevel = $derived(urlParams.level);
	let isSubLevel = $derived(isSubdistritalLevel(rawUrlLevel));
	let geoLevel = $derived<GeoLevel>(
		rawUrlLevel === 'pais' ? 'departamento' : isSubLevel ? 'distrito' : rawUrlLevel
	);
	let metricId = $derived(page.url.searchParams.get('metric') || 'agg_pob_censada');
	let scopeGeoId = $derived(urlParams.geo);
	let harmonizationMode = $state<CrosswalkMode>('fronteras_constantes');
	let weightCol = $state<'peso_poblacional' | 'peso_area'>('peso_poblacional');
	let viewMode = $state<CompareViewMode>('lado_a_lado');
	let sharedCamera = $state<MapCameraView>({ center: [-75.25, -9.25], zoom: 5.05 });
	let dblClickMode = $state<DoubleClickActionMode>('drill');
	let heroGeoId = $state<string | null>(null);

	const metricsQuery = createQuery(() => ({
		queryKey: ['catalog', 'metrics'],
		queryFn: () => api.getMetrics(),
		staleTime: 300_000
	}));

	let selectedMetricMeta = $derived(metricsQuery.data?.find((m) => m.metric_id === metricId) ?? null);
	let isBlockedNoComparable = $derived(selectedMetricMeta?.comparabilidad === 'no_comparable');
	let isHomologada = $derived(selectedMetricMeta?.comparabilidad === 'homologada');
	let isOfficialSeries = $derived(metricId.startsWith('agg_'));

	const scopeProfileQuery = createQuery(() => ({
		queryKey: ['comparar-scope-profile', datasetB, scopeGeoId],
		enabled: Boolean(scopeGeoId && scopeGeoId !== 'pais:PER'),
		queryFn: () => api.getTerritoryProfile(canonicalTerritoryGeoId(scopeGeoId as string), datasetB),
		staleTime: 300_000
	}));

	const officialCompareQuery = createQuery(() => ({
		queryKey: ['compare-official', datasetA, datasetB, geoLevel],
		enabled: !isSubLevel,
		queryFn: async () => {
			const [resA, resB] = await Promise.all([
				loadAggregateParquetViaMosaic(datasetA, geoLevel),
				loadAggregateParquetViaMosaic(datasetB, geoLevel)
			]);
			return { rowsA: resA.rows, rowsB: resB.rows };
		},
		staleTime: 300_000
	}));

	const intercensalArrowQuery = createQuery(() => ({
		queryKey: [
			'compare-intercensal',
			metricId,
			datasetA,
			datasetB,
			geoLevel,
			scopeGeoId,
			harmonizationMode,
			weightCol
		],
		enabled: !isOfficialSeries && !isBlockedNoComparable && !isSubLevel,
		queryFn: async () => {
			const buffer = await api.queryIntercensalArrow({
				metric_canonical_id: metricId,
				dataset_a: datasetA,
				dataset_b: datasetB,
				geo_level: geoLevel,
				parent_geo_id: scopeGeoId,
				mode: harmonizationMode,
				weight_col: weightCol
			});
			return { buffer, decoded: decodeArrowIpc(buffer) };
		}
	}));

	let territoryNameMap = $derived(
		buildTerritoryNameLookup(
			officialCompareQuery.data?.rowsA ?? [],
			officialCompareQuery.data?.rowsB ?? []
		)
	);

	let leftDatasetId = $derived(reversedDirection ? datasetB : datasetA);
	let rightDatasetId = $derived(reversedDirection ? datasetA : datasetB);
	let labelA = $derived(leftDatasetId === 'censo_2017' ? '2017' : '2025');
	let labelB = $derived(rightDatasetId === 'censo_2025' ? '2025' : '2017');

	let comparedRows = $derived(
		buildComparedRows({
			isBlockedNoComparable,
			isOfficialSeries,
			metricId,
			geoLevel,
			harmonizationMode,
			reversedDirection,
			datasetA,
			datasetB,
			scopeGeoId,
			displayMultiplier: selectedMetricMeta?.display_multiplier ?? 100,
			territoryNameMap,
			officialData: officialCompareQuery.data ?? null,
			intercensalRows: intercensalArrowQuery.data?.decoded.rows ?? null
		})
	);

	let compareSummary = $derived(
		buildCompareSummary({
			comparedRows,
			isOfficialSeries,
			metricId,
			labelA,
			labelB
		})
	);

	let activeProvenance = $derived(
		buildCompareProvenance({
			isOfficialSeries,
			arrowProvenance: intercensalArrowQuery.data?.decoded.provenance ?? null,
			comparedRows,
			datasetA: leftDatasetId,
			datasetB: rightDatasetId,
			metricId,
			geoLevel,
			scopeGeoId,
			harmonizationMode
		})
	);

	let isMicrodataPending = $derived(
		!isOfficialSeries &&
			!isBlockedNoComparable &&
			intercensalArrowQuery.isSuccess &&
			intercensalArrowQuery.data.decoded.rows.length === 0
	);

	let pmtilesFiles = $derived(
		resolveComparePmtiles({
			isOfficialSeries,
			geoLevel,
			harmonizationMode,
			datasetA,
			datasetB,
			leftDatasetId,
			rightDatasetId
		})
	);
	let pmtilesFileA = $derived(pmtilesFiles.pmtilesA);
	let pmtilesFileB = $derived(pmtilesFiles.pmtilesB);
	let pmtilesFileDelta = $derived(pmtilesFiles.pmtilesDelta);

	let mapRecordsA = $derived(toCompareMapRecords(comparedRows, 'valueA'));
	let mapRecordsB = $derived(toCompareMapRecords(comparedRows, 'valueB'));
	let mapRecordsDelta = $derived(toCompareMapRecords(comparedRows, 'deltaDisplay'));
	let levelUnit = $derived(
		metricId === 'agg_hogares_sobre_pob' ? 'ratio' : isOfficialSeries ? 'count' : 'percent'
	);
	let deltaUnit = $derived(isOfficialSeries ? 'pct' : 'pp');

	let scaleLevels = $derived(
		buildChoroplethScale(
			[...comparedRows.map((r) => r.valueA), ...comparedRows.map((r) => r.valueB)],
			{ method: 'quantiles', palette: 'viridis', nClasses: 5 }
		)
	);
	let scaleDelta = $derived(
		buildChoroplethScale(comparedRows.map((r) => r.deltaDisplay), {
			method: 'equal_interval',
			palette: 'rdbu',
			nClasses: 5
		})
	);

	let barData = $derived(buildCompareBarData(comparedRows));
	let tableRows = $derived(
		buildCompareTableRows(comparedRows, { isOfficialSeries, metricId, labelA, labelB })
	);

	let scopeLabel = $derived.by(() => {
		if (!scopeGeoId) return null;
		const terr = scopeProfileQuery.data?.territory;
		return terr ? `${terr.nombre} (${formatGeoLevelLabel(terr.geo_level)})` : scopeGeoId;
	});

	let scopeFocusBbox = $derived(
		scopeGeoId && scopeGeoId !== 'pais:PER'
			? extractScopeBbox((scopeProfileQuery.data?.territory as Record<string, unknown> | undefined)?.bbox)
			: null
	);

	let mapIsolatedPrefixA = $derived(
		resolveCompareScopePrefix(scopeGeoId, geoLevel, pmtilesFiles.useHarmPmtiles, leftDatasetId)
	);
	let mapIsolatedPrefixB = $derived(
		resolveCompareScopePrefix(scopeGeoId, geoLevel, pmtilesFiles.useHarmPmtiles, rightDatasetId)
	);
	let mapIsolatedPrefix = $derived(mapIsolatedPrefixB);

	let mapIsolatedGeoIds = $derived(
		scopeGeoId && scopeGeoId !== 'pais:PER' && !mapIsolatedPrefix ? [scopeGeoId] : null
	);

	function handleSelectScopeCandidate(candidate: TerritoryMatch): void {
		appUiState.setSelection([candidate.geo_id]);
		const nextLvl: GeoLevel =
			candidate.geo_level === 'departamento'
				? 'provincia'
				: candidate.geo_level === 'provincia'
					? 'distrito'
					: 'distrito';
		void applyUrlPatch({ geo: candidate.geo_id, level: nextLvl });
	}

	function handleCompareDoubleClick(gid: string): void {
		const canonical = canonicalTerritoryGeoId(gid);
		if (dblClickMode === 'modal') {
			heroGeoId = canonical;
			return;
		}
		const step = buildRouteDrillPatch(canonical);
		appUiState.setSelection([step.geo]);
		if (step.action === 'drill' && step.level) {
			void applyUrlPatch({ geo: step.geo, level: step.level });
		} else {
			heroGeoId = step.geo;
		}
	}

	function fmtFocusedVal(v: number | null): string {
		if (v === null) return '—';
		if (metricId === 'agg_hogares_sobre_pob') return formatDecimal(v, 3);
		if (isOfficialSeries) return formatIneiCount(Math.round(v));
		return formatPercent(v);
	}

	$effect(() => {
		appUiState.activeProvenance = activeProvenance;
	});
</script>

<svelte:head>
	<title>Comparador Intercensal 2017 ↔ 2025 · GeoQuipu</title>
</svelte:head>

<div class="mx-auto max-w-7xl space-y-4 px-3 py-4 sm:px-6">
	<header class="flex flex-wrap items-center justify-between gap-3">
		<div>
			<h1 class="text-xl font-bold text-slate-900 sm:text-2xl">
				Comparador Intercensal Armonizado (2017 ↔ 2025)
			</h1>
			<p class="text-xs text-slate-600">
				Sincronización simultánea de cámara, correspondencia territorial y bloqueo de métricas no comparables.
			</p>
		</div>
		{#if comparedRows.length > 0}
			<p class="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700">
				{formatIneiCount(comparedRows.length)} unidades territoriales ({geoLevel})
			</p>
		{/if}
	</header>

	<CompareBar
		metrics={metricsQuery.data ?? []}
		{metricId}
		{datasetA}
		{datasetB}
		{reversedDirection}
		{isOfficialSeries}
		{harmonizationMode}
		{weightCol}
		{viewMode}
		{scopeGeoId}
		{scopeLabel}
		selectedCount={appUiState.selectedGeoIds.length}
		onMetricChange={(m) => void applyUrlPatch({ metric: m })}
		onToggleReverse={() => (reversedDirection = !reversedDirection)}
		onHarmonizationModeChange={(mode) => {
			harmonizationMode = mode;
			appUiState.crosswalkMode = mode;
		}}
		onWeightColChange={(w) => (weightCol = w)}
		onViewModeChange={(vm) => (viewMode = vm)}
		onSelectScopeCandidate={handleSelectScopeCandidate}
		onClearScope={() => void applyUrlPatch({ geo: null })}
		onClearSelection={() => appUiState.clearSelection()}
	/>

	<MapHierarchyBar
		currentLevel={rawUrlLevel}
		{scopeGeoId}
		scopeTerritory={scopeProfileQuery.data?.territory ?? null}
		ancestors={scopeProfileQuery.data?.ancestors ?? []}
		{dblClickMode}
		onSelectLevel={(nextLvl) => void applyUrlPatch(resolveLevelTransition(nextLvl, scopeGeoId))}
		onSelectScopeGeo={(gid, lvl) => void applyUrlPatch({ geo: gid, level: lvl })}
		onChangeDblClickMode={(m) => (dblClickMode = m)}
	/>

	<CompareStatusNotices
		{metricId}
		{isBlockedNoComparable}
		{isHomologada}
		{isMicrodataPending}
		crosswalkMotivo={selectedMetricMeta?.crosswalk_motivo ?? null}
		queryError={intercensalArrowQuery.error}
		onSwitchOfficialPop={() => void applyUrlPatch({ metric: 'agg_pob_censada' })}
	/>

	{#if !isBlockedNoComparable}
		{#if compareSummary}
			<CompareSummaryCards
				summary={compareSummary}
				{isOfficialSeries}
				onSelectHighlight={(gid) => appUiState.setSelection([gid])}
			/>
		{/if}

		{#if viewMode === 'lado_a_lado'}
			<div class="grid grid-cols-1 gap-4 lg:grid-cols-2">
				{#each [{ label: 'Operativo A', ds: leftDatasetId, pmtiles: pmtilesFileA, isolatedPrefix: mapIsolatedPrefixA, title: leftDatasetId === 'censo_2017' ? 'Censo Nacional 2017' : 'Censo Nacional 2025', records: mapRecordsA }, { label: 'Operativo B', ds: rightDatasetId, pmtiles: pmtilesFileB, isolatedPrefix: mapIsolatedPrefixB, title: rightDatasetId === 'censo_2025' ? 'Censo Nacional 2025' : 'Censo Nacional 2017', records: mapRecordsB }] as pane (pane.label)}
					<section class="flex flex-col gap-2 rounded-xl border border-slate-200 bg-white p-3 shadow-2xs">
						<div class="flex items-center justify-between">
							<h2 class="text-sm font-bold text-slate-900">{pane.label} · {pane.title}</h2>
							<span class="font-mono text-[11px] text-slate-500">{pane.pmtiles}</span>
						</div>
						<div class="h-[420px] overflow-hidden rounded-lg border border-slate-200">
							<GeoMap
								pmtilesFile={pane.pmtiles}
								{geoLevel}
								records={pane.records}
								scale={scaleLevels}
								colorMode="choropleth"
								unit={levelUnit}
								valueLabel={pane.ds}
								selectedGeoIds={appUiState.selectedGeoIds}
								hoveredGeoId={appUiState.hoveredGeoId}
								isolatedGeoIds={mapIsolatedGeoIds}
								isolatedPrefix={pane.isolatedPrefix}
								focusBbox={scopeFocusBbox}
								cameraView={sharedCamera}
								doubleClickHint={dblClickMode === 'drill'
									? 'Doble clic para profundizar al siguiente nivel territorial'
									: 'Doble clic para ver ficha del territorio'}
								onSelectGeo={(gid, multi) => appUiState.toggleGeoSelection(gid, multi)}
								onDoubleClickGeo={handleCompareDoubleClick}
								onHoverGeo={(gid) => (appUiState.hoveredGeoId = gid)}
								onCameraChange={(cam) => (sharedCamera = cam)}
							/>
						</div>
					</section>
				{/each}
			</div>

			<MapLegend
				title="Escala comparativa común (Operativo A y B)"
				scale={scaleLevels}
				colorMode="choropleth"
				showControls={false}
				unit={levelUnit}
			/>
		{:else}
			<section class="space-y-3 rounded-xl border border-slate-200 bg-white p-3 shadow-2xs">
				<div class="flex items-center justify-between">
					<h2 class="text-sm font-bold text-slate-900">Mapa de cambio neto (Δ {labelB} − {labelA})</h2>
					<span class="font-mono text-[11px] text-slate-500">{pmtilesFileDelta}</span>
				</div>
				<div class="h-[460px] overflow-hidden rounded-lg border border-slate-200">
					<GeoMap
						pmtilesFile={pmtilesFileDelta}
						{geoLevel}
						records={mapRecordsDelta}
						scale={scaleDelta}
						colorMode="choropleth"
						unit={deltaUnit}
						valueLabel={isOfficialSeries ? 'Cambio porcentual (%)' : 'Delta (p.p.)'}
						selectedGeoIds={appUiState.selectedGeoIds}
						hoveredGeoId={appUiState.hoveredGeoId}
						isolatedGeoIds={mapIsolatedGeoIds}
						isolatedPrefix={mapIsolatedPrefix}
						focusBbox={scopeFocusBbox}
						cameraView={sharedCamera}
						doubleClickHint={dblClickMode === 'drill'
							? 'Doble clic para profundizar al siguiente nivel territorial'
							: 'Doble clic para ver ficha del territorio'}
						onSelectGeo={(gid, multi) => appUiState.toggleGeoSelection(gid, multi)}
						onDoubleClickGeo={handleCompareDoubleClick}
						onHoverGeo={(gid) => (appUiState.hoveredGeoId = gid)}
						onCameraChange={(cam) => (sharedCamera = cam)}
					/>
				</div>
				<MapLegend
					title={`Escala divergente de variación (${isOfficialSeries ? '% cambio' : 'puntos porcentuales'})`}
					scale={scaleDelta}
					colorMode="choropleth"
					showControls={false}
					unit={deltaUnit}
				/>
			</section>
		{/if}

		{#if activeProvenance}
			<ProvenanceBadge provenance={activeProvenance} compact={true} />
		{/if}

		<div class="grid grid-cols-1 gap-4 lg:grid-cols-12">
			<div class="lg:col-span-5">
				<UPlotChart
					title={`Mayores variaciones (${labelA} ↔ ${labelB})`}
					subtitle={isOfficialSeries ? 'Variación porcentual oficial' : 'Diferencia en puntos porcentuales'}
					bars={barData}
					unitLabel={isOfficialSeries ? '%' : 'p.p.'}
					onSelectBar={(bar) => bar.geoIds?.[0] && appUiState.toggleGeoSelection(bar.geoIds[0], false)}
				/>
			</div>
			<div class="lg:col-span-7">
				<GeoTable
					rows={tableRows}
					valueLabel={isOfficialSeries ? 'Cambio (%)' : 'Delta (p.p.)'}
					unit={deltaUnit}
					selectedGeoIds={appUiState.selectedGeoIds}
					hoveredGeoId={appUiState.hoveredGeoId}
					provenance={activeProvenance}
					rawArrowBuffer={!isOfficialSeries && intercensalArrowQuery.data ? intercensalArrowQuery.data.buffer : null}
					exportPrefix={`geoquipu_intercensal_${geoLevel}`}
					onSelectRow={(gid, multi) => appUiState.toggleGeoSelection(gid, multi)}
					onHoverRow={(gid) => (appUiState.hoveredGeoId = gid)}
				/>
			</div>
		</div>

		{#if appUiState.selectedGeoIds.length > 0}
			<CompareFocusedBanner
				focused={comparedRows.find((r) => r.geo_id === appUiState.selectedGeoIds[0])}
				{labelA}
				{labelB}
				{isOfficialSeries}
				formatValue={fmtFocusedVal}
			/>
		{/if}
	{/if}

	{#if heroGeoId}
		<TerritoryHeroModal
			geoId={heroGeoId}
			initialDatasetId={rightDatasetId === 'censo_2017' ? 'censo_2017' : 'censo_2025'}
			focusBbox={scopeFocusBbox}
			onExploreScope={(gid, lvl) => void applyUrlPatch({ geo: gid, level: lvl })}
			onClose={() => (heroGeoId = null)}
		/>
	{/if}
</div>
