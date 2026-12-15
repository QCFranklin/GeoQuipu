<script lang="ts">
	import { page } from '$app/state';
	import { createQuery } from '@tanstack/svelte-query';
	import {
		createGeoQuipuClient,
		formatApiErrorMessage,
		pollJobUntilDone
	} from '$lib/api/query-client';
	import type { AnalysisProvenance, GeoLevel } from '$lib/api/types';
	import { decodeArrowIpc } from '$lib/arrow/decoder';
	import {
		buildChoroplethScale,
		type LisaClusterCode
	} from '$lib/color/scales';
	import PerspectiveWorkbench from '$lib/components/charts/PerspectiveWorkbench.svelte';
	import LabControlsBar from '$lib/components/laboratorio/LabControlsBar.svelte';
	import LabRightColumn from '$lib/components/laboratorio/LabRightColumn.svelte';
	import LabSummaryCards from '$lib/components/laboratorio/LabSummaryCards.svelte';
	import GeoMap from '$lib/components/map/GeoMap.svelte';
	import MapHierarchyBar from '$lib/components/map/MapHierarchyBar.svelte';
	import MapLegend from '$lib/components/map/MapLegend.svelte';
	import TerritoryHeroModal from '$lib/components/territory/TerritoryHeroModal.svelte';
	import ProvenanceBadge from '$lib/components/ui/ProvenanceBadge.svelte';
	import { extractScopeBbox, FALLBACK_DATASETS } from '$lib/explorador/explorer-helpers';
	import { formatIneiCount } from '$lib/format';
	import {
		buildClassicShrinkagePoints,
		buildLabMapRecords,
		buildLabTableRows,
		buildLisaClusterCounts,
		buildMoranScatterPoints,
		resolveAggField,
		resolveClassicAggRatio,
		resolveLabUnit,
		type LabLayerMode,
		type LabScatterMode
	} from '$lib/laboratorio/lab-helpers';
	import { applyUrlPatch, appUiState, parseUrlParams } from '$lib/state/url-state.svelte';
	import {
		buildFilterPrefixForScope,
		buildRouteDrillPatch,
		isSubdistritalLevel,
		resolveLevelTransition,
		type DoubleClickActionMode
	} from '$lib/territory/hierarchy';

	const api = createGeoQuipuClient();

	let urlParams = $derived(parseUrlParams(page.url.searchParams, page.url.pathname));
	let datasetId = $derived(urlParams.dataset);
	let explicitLevel = $derived(page.url.searchParams.get('level'));
	let rawUrlLevel = $derived<GeoLevel>(urlParams.level);
	let isSubLevel = $derived(isSubdistritalLevel(rawUrlLevel));
	let geoLevel = $derived<GeoLevel>(
		explicitLevel === 'provincia' || explicitLevel === 'distrito' ? explicitLevel : isSubLevel ? 'distrito' : 'provincia'
	);
	let metricId = $derived(page.url.searchParams.get('metric') || 'agg_hogares_sobre_pob');
	let scopeGeoId = $derived(urlParams.geo);
	let dblClickMode = $state<DoubleClickActionMode>('drill');

	type ClassicOp = 'wilson_ci' | 'empirical_bayes';
	type SpatialOp = 'moran_global' | 'lisa_local';

	let classicOp = $state<ClassicOp>('wilson_ci');
	let spatialOp = $state<SpatialOp>('lisa_local');
	let weightsType = $state<'queen' | 'knn'>('queen');
	let knnK = $state<number>(6);
	let fdrAlpha = $state<number>(0.05);
	let permutations = $state<number>(499);
	let layerMode = $state<LabLayerMode>('spatial');
	let scatterMode = $state<LabScatterMode>('moran');
	let activeLisaFilter = $state<LisaClusterCode | null>(null);
	let jobProgressMsg = $state<string | null>(null);
	let showWorkbench = $state(false);
	let heroGeoId = $state<string | null>(null);

	function openWorkbench(): void {
		showWorkbench = !showWorkbench;
	}

	const datasetsQuery = createQuery(() => ({
		queryKey: ['catalog', 'datasets'],
		queryFn: () => api.getDatasets(),
		staleTime: 300_000
	}));

	const metricsQuery = createQuery(() => ({
		queryKey: ['catalog', 'metrics'],
		queryFn: () => api.getMetrics(),
		staleTime: 300_000
	}));

	let selectedMetricMeta = $derived(metricsQuery.data?.find((m) => m.metric_id === metricId) ?? null);
	let aggField = $derived(resolveAggField(metricId));
	let classicAggRatio = $derived(resolveClassicAggRatio(metricId));
	let activeUnit = $derived(resolveLabUnit(metricId, selectedMetricMeta?.unit));
	let classicUnit = $derived(classicAggRatio ? 'ratio' : activeUnit);
	let isOfficialCount = $derived(aggField !== null && !aggField.includes('sobre'));

	const scopeProfileQuery = createQuery(() => ({
		queryKey: ['lab-scope-profile', datasetId, scopeGeoId],
		enabled: Boolean(scopeGeoId && scopeGeoId !== 'pais:PER'),
		queryFn: () => api.getTerritoryProfile(scopeGeoId as string, datasetId),
		staleTime: 300_000
	}));

	const classicQuery = createQuery(() => ({
		queryKey: ['lab-classic', datasetId, metricId, geoLevel, scopeGeoId, classicOp, classicAggRatio],
		enabled: !isSubLevel,
		queryFn: async () => {
			const res = await api.runClassicStatsArrow({
				operation: classicOp,
				params: classicOp === 'wilson_ci' ? { confidence: 0.95 } : { by_parent: true },
				dataset_id: datasetId,
				metric_id: classicAggRatio ? null : metricId,
				agg_ratio: classicAggRatio,
				geo_level: geoLevel,
				parent_geo_id: scopeGeoId
			});
			if (res.kind === 'job') {
				jobProgressMsg = `Calculando ${classicOp} en cola (${res.job.job_id})…`;
				const done = await pollJobUntilDone(api, res.job.job_id);
				jobProgressMsg = null;
				const payload = done.result as Record<string, unknown> | null;
				return {
					buffer: null as ArrayBuffer | null,
					rows: (payload?.values ?? payload?.rows ?? []) as Record<string, unknown>[],
					summary: (payload?.summary as Record<string, unknown> | null) ?? null,
					provenance: (payload?.provenance as AnalysisProvenance | null) ?? null
				};
			}
			const decoded = decodeArrowIpc(res.buffer);
			return {
				buffer: res.buffer,
				rows: decoded.rows,
				summary: decoded.summary,
				provenance: decoded.provenance
			};
		}
	}));

	const spatialQuery = createQuery(() => ({
		queryKey: [
			'lab-spatial',
			datasetId,
			metricId,
			geoLevel,
			scopeGeoId,
			spatialOp,
			weightsType,
			knnK,
			fdrAlpha,
			permutations
		],
		enabled: !isSubLevel,
		queryFn: async () => {
			const weightsSpec: Record<string, unknown> =
				weightsType === 'knn'
					? { type: 'knn', k: knnK, islands_policy: 'knn1' }
					: { type: 'queen', islands_policy: 'knn1' };
			const params: Record<string, unknown> = {
				weights: weightsSpec,
				permutations,
				seed: 42
			};
			if (spatialOp === 'lisa_local') {
				params.alpha = fdrAlpha;
				params.apply_fdr = true;
			}
			const res = await api.runSpatialStatsArrow({
				operation: spatialOp,
				params,
				dataset_id: datasetId,
				metric_id: aggField ? null : metricId,
				agg_field: aggField,
				geo_level: geoLevel,
				parent_geo_id: scopeGeoId
			});
			if (res.kind === 'job') {
				jobProgressMsg = `Ejecutando ${spatialOp} (${weightsType})…`;
				const done = await pollJobUntilDone(api, res.job.job_id, {
					onTick: (st) => {
						jobProgressMsg = `Job ${st.operation}: ${Math.round((st.progress ?? 0) * 100)}%`;
					}
				});
				jobProgressMsg = null;
				const payload = done.result as Record<string, unknown> | null;
				return {
					buffer: null as ArrayBuffer | null,
					rows: (payload?.values ?? payload?.rows ?? []) as Record<string, unknown>[],
					summary: (payload?.summary as Record<string, unknown> | null) ?? null,
					provenance: (payload?.provenance as AnalysisProvenance | null) ?? null
				};
			}
			const decoded = decodeArrowIpc(res.buffer);
			return {
				buffer: res.buffer,
				rows: decoded.rows,
				summary: decoded.summary,
				provenance: decoded.provenance
			};
		}
	}));

	let spatialRows = $derived(spatialQuery.data?.rows ?? []);
	let classicRows = $derived(classicQuery.data?.rows ?? []);
	let spatialSummary = $derived(spatialQuery.data?.summary ?? null);
	let classicSummary = $derived(classicQuery.data?.summary ?? null);
	let lisaCounts = $derived(buildLisaClusterCounts(spatialOp, spatialRows));

	let activeProvenance = $derived(
		layerMode === 'classic'
			? (classicQuery.data?.provenance ?? spatialQuery.data?.provenance ?? null)
			: (spatialQuery.data?.provenance ?? classicQuery.data?.provenance ?? null)
	);

	let displayedUnit = $derived(layerMode === 'classic' ? classicUnit : activeUnit);
	let isLisaMap = $derived(layerMode === 'spatial' && spatialOp === 'lisa_local' && spatialRows.length > 0);

	let mapRecords = $derived(
		buildLabMapRecords({
			layerMode,
			spatialOp,
			classicOp,
			spatialRows,
			classicRows,
			unit: activeUnit,
			classicUnit,
			isOfficialCount
		})
	);

	let mapScale = $derived(
		buildChoroplethScale(
			mapRecords.map((r) => (r.suppressed ? null : r.value)),
			{
				method: appUiState.classification,
				palette: appUiState.palette,
				nClasses: appUiState.nClasses
			}
		)
	);

	let effectiveScatterMode = $derived<LabScatterMode>(
		classicOp === 'empirical_bayes' && scatterMode === 'eb_shrinkage' ? 'eb_shrinkage' : 'moran'
	);

	let scatterPoints = $derived(
		effectiveScatterMode === 'eb_shrinkage'
			? buildClassicShrinkagePoints(classicRows, classicUnit)
			: buildMoranScatterPoints(spatialOp, spatialRows)
	);

	let tableRows = $derived(
		buildLabTableRows({
			layerMode,
			spatialOp,
			classicOp,
			spatialRows,
			classicRows,
			unit: activeUnit,
			classicUnit,
			isOfficialCount
		})
	);

	let workbenchRows = $derived(layerMode === 'classic' && classicRows.length > 0 ? classicRows : spatialRows.length > 0 ? spatialRows : classicRows);

	let scopeFocusBbox = $derived(
		scopeGeoId && scopeGeoId !== 'pais:PER'
			? extractScopeBbox((scopeProfileQuery.data?.territory as Record<string, unknown> | undefined)?.bbox)
			: null
	);
	let labIsolatedPrefix = $derived(buildFilterPrefixForScope(scopeGeoId, geoLevel));

	function handleLabDoubleClick(gid: string): void {
		if (dblClickMode === 'modal') {
			heroGeoId = gid;
			return;
		}
		const step = buildRouteDrillPatch(gid);
		appUiState.setSelection([step.geo]);
		if (step.action === 'drill' && step.level) {
			const nextLvl = step.geo.startsWith('dpto:') ? 'distrito' : step.level;
			void applyUrlPatch({ geo: step.geo, level: nextLvl });
		} else {
			heroGeoId = step.geo;
		}
	}

	$effect(() => {
		appUiState.activeProvenance = activeProvenance;
	});
</script>

<svelte:head>
	<title>Laboratorio Geoestadístico · GeoQuipu</title>
</svelte:head>

<div class="mx-auto max-w-7xl space-y-4 px-3 py-4 sm:px-6">
	<header class="flex flex-wrap items-center justify-between gap-3">
		<div>
			<h1 class="text-xl font-bold text-slate-900 sm:text-2xl">
				Laboratorio Estadístico y Espacial
			</h1>
			<p class="text-xs text-slate-600">
				IC de Wilson, Bayes Empírico, I de Moran global y LISA con FDR (α={fdrAlpha},
				{permutations} perm., {weightsType === 'knn' ? `knn k=${knnK}` : 'queen + knn1'}).
			</p>
		</div>
		<button
			type="button"
			onclick={openWorkbench}
			class="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 shadow-2xs hover:bg-slate-50"
		>
			{showWorkbench ? 'Ocultar Workbench Multidimensional' : 'Abrir Workbench Multidimensional'}
		</button>
	</header>

	<LabControlsBar
		datasets={datasetsQuery.data ?? FALLBACK_DATASETS}
		metrics={metricsQuery.data ?? []}
		{datasetId}
		{metricId}
		{classicOp}
		{spatialOp}
		{weightsType}
		{knnK}
		{fdrAlpha}
		{permutations}
		{layerMode}
		selectedCount={appUiState.selectedGeoIds.length}
		onDatasetChange={(ds) => void applyUrlPatch({ dataset: ds })}
		onMetricChange={(m) => void applyUrlPatch({ metric: m })}
		onClassicOpChange={(op) => {
			classicOp = op;
			if (op === 'empirical_bayes') layerMode = 'classic';
		}}
		onSpatialOpChange={(op) => {
			spatialOp = op;
			layerMode = 'spatial';
			scatterMode = 'moran';
		}}
		onWeightsTypeChange={(w) => (weightsType = w)}
		onKnnKChange={(k) => (knnK = k)}
		onFdrAlphaChange={(alpha) => (fdrAlpha = alpha)}
		onPermutationsChange={(perm) => (permutations = perm)}
		onLayerModeChange={(mode) => (layerMode = mode)}
		onClearSelection={() => appUiState.clearSelection()}
	/>

	<MapHierarchyBar
		currentLevel={explicitLevel ? rawUrlLevel : geoLevel}
		{scopeGeoId}
		scopeTerritory={scopeProfileQuery.data?.territory ?? null}
		ancestors={scopeProfileQuery.data?.ancestors ?? []}
		{dblClickMode}
		onSelectLevel={(nextLvl) => void applyUrlPatch(resolveLevelTransition(nextLvl, scopeGeoId))}
		onSelectScopeGeo={(gid, lvl) => void applyUrlPatch({ geo: gid, level: lvl })}
		onChangeDblClickMode={(m) => (dblClickMode = m)}
	/>

	{#if explicitLevel === 'pais' || explicitLevel === 'departamento'}
		<div role="status" class="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-[11px] text-slate-700">
			El análisis espacial requiere al menos 30 unidades territoriales (cálculo ejecutado sobre <strong>provincia</strong>, 196 unidades).
		</div>
	{/if}

	{#if jobProgressMsg}
		<div role="status" class="rounded-lg border border-teal-200 bg-teal-50 px-3 py-2 text-xs font-medium text-teal-900">
			{jobProgressMsg}
		</div>
	{/if}

	{#if spatialQuery.isError}
		<div role="alert" class="rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
			<p class="font-semibold">Análisis espacial no disponible para esta selección:</p>
			<p class="mt-0.5">{formatApiErrorMessage(spatialQuery.error)}</p>
			{#if !aggField}
				<button
					type="button"
					onclick={() => void applyUrlPatch({ metric: 'agg_hogares_sobre_pob' })}
					class="mt-2 rounded bg-amber-900 px-2.5 py-1 font-semibold text-white hover:bg-amber-950"
				>
					Analizar razón oficial Hogares / Población
				</button>
			{/if}
		</div>
	{/if}

	<LabSummaryCards
		{spatialOp}
		{classicOp}
		{spatialSummary}
		{classicSummary}
		{lisaCounts}
		{weightsType}
		{knnK}
		{permutations}
		{classicUnit}
	/>

	<ProvenanceBadge provenance={activeProvenance} compact={true} />

	<div class="grid grid-cols-1 gap-4 lg:grid-cols-12">
		<div class="space-y-3 lg:col-span-7">
			<div class="h-[460px] overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xs">
				<GeoMap
					pmtilesFile={`${datasetId}.pmtiles`}
					{geoLevel}
					records={mapRecords}
					scale={mapScale}
					colorMode={isLisaMap ? 'lisa' : 'choropleth'}
					{activeLisaFilter}
					unit={displayedUnit}
					valueLabel={layerMode === 'classic'
						? classicOp === 'empirical_bayes'
							? 'Tasa Bayes Empírica'
							: 'Estimación Wilson'
						: spatialOp === 'lisa_local'
							? 'Valor / Clúster LISA'
							: 'Valor observado'}
					selectedGeoIds={appUiState.selectedGeoIds}
					hoveredGeoId={appUiState.hoveredGeoId}
					isolatedPrefix={labIsolatedPrefix}
					focusBbox={scopeFocusBbox}
					doubleClickHint={dblClickMode === 'drill'
						? 'Doble clic para profundizar al siguiente nivel territorial'
						: 'Doble clic para ver ficha del territorio'}
					onSelectGeo={(gid, multi) => appUiState.toggleGeoSelection(gid, multi)}
					onDoubleClickGeo={handleLabDoubleClick}
					onHoverGeo={(gid) => (appUiState.hoveredGeoId = gid)}
				/>
			</div>
			<MapLegend
				title={isLisaMap
					? 'Clústeres LISA con corrección FDR'
					: layerMode === 'classic'
						? classicOp === 'empirical_bayes'
							? 'Tasa suavizada (Bayes Empírico)'
							: 'Estimación puntual (IC Wilson 95%)'
						: 'Distribución territorial del indicador'}
				scale={mapScale}
				unit={displayedUnit}
				colorMode={isLisaMap ? 'lisa' : 'choropleth'}
				method={appUiState.classification}
				palette={appUiState.palette}
				nClasses={appUiState.nClasses}
				hasSuppressed={tableRows.some((r) => r.suppressed)}
				hasLowReliability={tableRows.some((r) => r.lowReliability)}
				showControls={!isLisaMap}
				{activeLisaFilter}
				onMethodChange={(m) => (appUiState.classification = m)}
				onPaletteChange={(p) => (appUiState.palette = p)}
				onClassesChange={(n) => (appUiState.nClasses = n)}
				onLisaFilterChange={(code) => (activeLisaFilter = code)}
			/>
		</div>

		<LabRightColumn
			{classicOp}
			{spatialOp}
			{layerMode}
			{effectiveScatterMode}
			{classicUnit}
			{displayedUnit}
			{datasetId}
			{geoLevel}
			{scatterPoints}
			{tableRows}
			{activeProvenance}
			rawArrowBuffer={layerMode === 'classic'
				? (classicQuery.data?.buffer ?? spatialQuery.data?.buffer ?? null)
				: (spatialQuery.data?.buffer ?? classicQuery.data?.buffer ?? null)}
			onSelectScatterMode={(m) => (scatterMode = m)}
		/>
	</div>

	{#if showWorkbench}
		<PerspectiveWorkbench
			rows={workbenchRows}
			title={`Workbench Multidimensional · ${layerMode === 'classic' ? classicOp : spatialOp} (${formatIneiCount(workbenchRows.length)} ${geoLevel}s)`}
		/>
	{/if}

	{#if heroGeoId}
		<TerritoryHeroModal
			geoId={heroGeoId}
			initialDatasetId={datasetId === 'censo_2017' ? 'censo_2017' : 'censo_2025'}
			focusBbox={scopeFocusBbox}
			onExploreScope={(gid, lvl) => void applyUrlPatch({ geo: gid, level: lvl })}
			onClose={() => (heroGeoId = null)}
		/>
	{/if}
</div>
