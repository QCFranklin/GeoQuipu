<script lang="ts">
	import { page } from '$app/state';
	import { createQuery } from '@tanstack/svelte-query';
	import {
		createGeoQuipuClient,
		formatApiErrorMessage,
		pollJobUntilDone
	} from '$lib/api/query-client';
	import type {
		AnalysisProvenance,
		GeoLevel,
		MetricDetail,
		TerritoryMatch
	} from '$lib/api/types';
	import catalogSnapshot from '$lib/generated/catalog.json';
	import { decodeArrowIpc } from '$lib/arrow/decoder';
	import { buildChoroplethScale } from '$lib/color/scales';
	import DatasetPicker from '$lib/components/controls/DatasetPicker.svelte';
	import MetricPicker from '$lib/components/controls/MetricPicker.svelte';
	import TerritorySearch from '$lib/components/controls/TerritorySearch.svelte';
	import ExplorerChartsPanel from '$lib/components/explorador/ExplorerChartsPanel.svelte';
	import ExplorerKpiStrip from '$lib/components/explorador/ExplorerKpiStrip.svelte';
	import ExplorerScopeBar from '$lib/components/explorador/ExplorerScopeBar.svelte';
	import ExplorerDataNotice from '$lib/components/explorador/ExplorerDataNotice.svelte';
	import GeoMap from '$lib/components/map/GeoMap.svelte';
	import MapHierarchyBar from '$lib/components/map/MapHierarchyBar.svelte';
	import type { MapFeatureDatum } from '$lib/components/map/map-labels';
	import GeoTable from '$lib/components/table/GeoTable.svelte';
	import TerritoryHeroModal from '$lib/components/territory/TerritoryHeroModal.svelte';
	import ProvenanceBadge from '$lib/components/ui/ProvenanceBadge.svelte';
	import {
		buildExplorerKpiSummary,
		buildExplorerProvenance,
		buildExplorerRows,
		buildHistogramBars,
		buildScatterPoints,
		extractScopeBbox,
		FALLBACK_DATASETS,
		formatNationalBannerValue,
		matchesGeoScope,
		resolveExplorerTitle,
		resolveExplorerUnit
	} from '$lib/explorador/explorer-helpers';
	import { formatGeoLevelLabel, formatIneiCount } from '$lib/format';
	import {
		loadAggregateParquetViaMosaic,
		type AggregateParquetRow
	} from '$lib/mosaic/coordinator';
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
	let geoLevel = $derived(urlParams.level);
	let isSubLevel = $derived(isSubdistritalLevel(geoLevel));
	let mapGeoLevel = $derived<GeoLevel>(
		geoLevel === 'pais' || isSubLevel
			? isSubLevel
				? 'distrito'
				: 'departamento'
			: geoLevel
	);
	let metricId = $derived.by(() => {
		const raw = page.url.searchParams.get('metric');
		return raw || 'agg_pob_censada';
	});
	let scopeGeoId = $derived(urlParams.geo);
	let catalogDetails = (catalogSnapshot as { metric_details?: Record<string, MetricDetail> })
		.metric_details;
	let selectedCatalogDetail = $derived(catalogDetails?.[metricId] ?? null);

	let isolateScopeOnMap = $state(true);
	let dblClickMode = $state<DoubleClickActionMode>('drill');
	let heroGeoId = $state<string | null>(null);
	let classicJobProgress = $state<string | null>(null);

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

	const scopeProfileQuery = createQuery(() => ({
		queryKey: ['explorar-scope-profile', datasetId, scopeGeoId],
		enabled: Boolean(scopeGeoId && scopeGeoId !== 'pais:PER'),
		queryFn: () => api.getTerritoryProfile(scopeGeoId as string, datasetId),
		staleTime: 300_000
	}));

	const mosaicQuery = createQuery(() => ({
		queryKey: ['mosaic', 'web-parquet', datasetId, mapGeoLevel],
		enabled: !isSubLevel,
		queryFn: () => loadAggregateParquetViaMosaic(datasetId, mapGeoLevel),
		staleTime: 300_000
	}));

	const nationalMosaicQuery = createQuery(() => ({
		queryKey: ['mosaic', 'web-parquet', datasetId, 'pais'],
		enabled:
			geoLevel === 'pais' &&
			metricId.startsWith('agg_') &&
			metricId !== 'agg_hogares_sobre_pob',
		queryFn: () => loadAggregateParquetViaMosaic(datasetId, 'pais'),
		staleTime: 300_000
	}));

	const nationalIndicatorQuery = createQuery(() => ({
		queryKey: ['indicator-arrow', datasetId, metricId, 'pais'],
		enabled: geoLevel === 'pais' && !metricId.startsWith('agg_'),
		queryFn: async () => {
			const buffer = await api.queryIndicatorArrow({
				dataset_id: datasetId,
				metric_id: metricId,
				geo_level: 'pais',
				parent_geo_id: null,
				methods: ['wilson_ci'],
				mode: 'auto'
			});
			return decodeArrowIpc(buffer);
		}
	}));

	const indicatorArrowQuery = createQuery(() => ({
		queryKey: ['indicator-arrow', datasetId, metricId, mapGeoLevel, scopeGeoId],
		enabled: !metricId.startsWith('agg_') && !isSubLevel,
		queryFn: async () => {
			const safeParent = scopeGeoId && scopeGeoId !== 'pais:PER' ? scopeGeoId : null;
			const buffer = await api.queryIndicatorArrow({
				dataset_id: datasetId,
				metric_id: metricId,
				geo_level: mapGeoLevel,
				parent_geo_id: safeParent,
				methods: ['wilson_ci'],
				mode: 'auto'
			});
			return { buffer, decoded: decodeArrowIpc(buffer) };
		}
	}));

	const classicArrowQuery = createQuery(() => ({
		queryKey: ['stats-classic-arrow', datasetId, mapGeoLevel, scopeGeoId],
		enabled: metricId === 'agg_hogares_sobre_pob' && !isSubLevel,
		queryFn: async () => {
			classicJobProgress = null;
			const safeParent = scopeGeoId && scopeGeoId !== 'pais:PER' ? scopeGeoId : null;
			const res = await api.runClassicStatsArrow({
				operation: 'wilson_ci',
				dataset_id: datasetId,
				agg_ratio: 'hogares_sobre_pob',
				geo_level: mapGeoLevel,
				parent_geo_id: safeParent
			});
			if (res.kind === 'job') {
				classicJobProgress = `Calculando Wilson CI en cola (${res.job.job_id})…`;
				const done = await pollJobUntilDone(api, res.job.job_id, {
					onTick: (st) => {
						classicJobProgress = `Calculando Wilson CI: ${Math.round((st.progress ?? 0) * 100)}%`;
					}
				});
				classicJobProgress = null;
				const payload = done.result as Record<string, unknown> | null;
				return {
					buffer: null as ArrayBuffer | null,
					rows: (payload?.values ?? payload?.rows ?? []) as Record<string, unknown>[],
					provenance: (payload?.provenance as AnalysisProvenance | null) ?? null
				};
			}
			const decoded = decodeArrowIpc(res.buffer);
			return { buffer: res.buffer, rows: decoded.rows, provenance: decoded.provenance };
		}
	}));

	let selectedDatasetMeta = $derived(
		datasetsQuery.data?.find((d) => d.dataset_id === datasetId) ?? null
	);
	let selectedMetricMeta = $derived(metricsQuery.data?.find((m) => m.metric_id === metricId) ?? null);
	let activeUnit = $derived(resolveExplorerUnit(metricId, selectedMetricMeta?.unit));
	let activeTitle = $derived(resolveExplorerTitle(metricId, selectedMetricMeta?.nombre));

	let mosaicFiltered = $derived.by((): AggregateParquetRow[] => {
		const raw = mosaicQuery.data?.rows ?? [];
		if (!scopeGeoId || scopeGeoId === 'pais:PER') return raw;
		return raw.filter((r) => matchesGeoScope(r.geo_id, r.parent_geo_id, scopeGeoId, mapGeoLevel));
	});

	let unifiedRows = $derived(
		buildExplorerRows({
			metricId,
			activeUnit,
			classicRows: classicArrowQuery.data?.rows ?? null,
			indicatorRows: indicatorArrowQuery.data?.decoded.rows ?? null,
			mosaicFiltered,
			mosaicAll: mosaicQuery.data?.rows ?? []
		})
	);

	let activeProvenance = $derived(
		buildExplorerProvenance({
			metricId,
			datasetId,
			mapGeoLevel,
			scopeGeoId,
			classicProvenance: classicArrowQuery.data?.provenance ?? null,
			indicatorProvenance: indicatorArrowQuery.data?.decoded.provenance ?? null,
			mosaicCount: mosaicFiltered.length
		})
	);

	$effect(() => {
		appUiState.activeProvenance = activeProvenance;
	});

	$effect(() => {
		if (appUiState.activeChartPayload?.metric_id && appUiState.activeChartPayload.metric_id !== metricId) {
			appUiState.activeChartPayload = null;
		}
	});

	let activeScale = $derived(
		buildChoroplethScale(
			unifiedRows.map((r) => (r.suppressed ? null : r.value)),
			{ method: appUiState.classification, nClasses: appUiState.nClasses, palette: appUiState.palette }
		)
	);

	let mapRecords = $derived(
		unifiedRows.map(
			(r): MapFeatureDatum => ({
				geo_id: r.geo_id,
				nombre: r.nombre,
				value: r.value,
				ci_low: r.ci_low,
				ci_high: r.ci_high,
				n: r.n,
				suppressed: r.suppressed,
				lowReliability: r.lowReliability
			})
		)
	);

	let scopeLabel = $derived.by(() => {
		if (!scopeGeoId) return null;
		const terr = scopeProfileQuery.data?.territory;
		return terr ? `${terr.nombre} (${formatGeoLevelLabel(terr.geo_level)})` : scopeGeoId;
	});

	let scopeFocusBbox = $derived(
		isolateScopeOnMap && scopeGeoId && scopeGeoId !== 'pais:PER'
			? extractScopeBbox((scopeProfileQuery.data?.territory as Record<string, unknown> | undefined)?.bbox)
			: null
	);

	let mapIsolatedPrefix = $derived(
		isolateScopeOnMap ? buildFilterPrefixForScope(scopeGeoId, mapGeoLevel) : null
	);

	let mapIsolatedGeoIds = $derived(
		isolateScopeOnMap && scopeGeoId && scopeGeoId !== 'pais:PER' && !mapIsolatedPrefix
			? [scopeGeoId]
			: null
	);

	let nationalBannerValue = $derived(
		formatNationalBannerValue({
			geoLevel,
			metricId,
			activeUnit,
			indicatorRow: nationalIndicatorQuery.data?.rows?.[0] ?? null,
			nationalMosaicRow: nationalMosaicQuery.data?.rows?.[0] ?? null
		})
	);

	let scopeKpiSummary = $derived(buildExplorerKpiSummary(unifiedRows, activeUnit));
	let histogramBars = $derived(
		buildHistogramBars(unifiedRows, activeScale, activeUnit, appUiState.activeChartPayload?.rows ?? null)
	);
	let scatterYLabel = $derived(metricId === 'agg_pob_censada' ? 'Hogares censados' : activeTitle);
	let scatterPoints = $derived(
		buildScatterPoints(unifiedRows, mosaicFiltered, metricId, appUiState.selectedGeoIds)
	);

	let activeQueryError = $derived(
		indicatorArrowQuery.error ??
			classicArrowQuery.error ??
			mosaicQuery.error ??
			null
	);
	let isQueryLoading = $derived(
		!isSubLevel &&
			((!metricId.startsWith('agg_') && indicatorArrowQuery.isPending) ||
				(metricId === 'agg_hogares_sobre_pob' && classicArrowQuery.isPending) ||
				(metricId.startsWith('agg_') &&
					metricId !== 'agg_hogares_sobre_pob' &&
					mosaicQuery.isPending))
	);

	function handleSelectTerritoryCandidate(candidate: TerritoryMatch): void {
		appUiState.setSelection([candidate.geo_id]);
		isolateScopeOnMap = true;
		const nextLvl: GeoLevel =
			candidate.geo_level === 'departamento'
				? 'provincia'
				: candidate.geo_level === 'provincia'
					? 'distrito'
					: 'distrito';
		void applyUrlPatch({ geo: candidate.geo_id, level: nextLvl });
	}

	function handleExploreDoubleClick(gid: string): void {
		if (dblClickMode === 'modal') {
			heroGeoId = gid;
			return;
		}
		const step = buildRouteDrillPatch(gid);
		if (step.action === 'drill' && step.level) {
			isolateScopeOnMap = true;
			appUiState.setSelection([step.geo]);
			void applyUrlPatch({ geo: step.geo, level: step.level });
		} else {
			appUiState.setSelection([step.geo]);
			heroGeoId = step.geo;
		}
	}
</script>

<svelte:head>
	<title>Explorar · GeoQuipu</title>
</svelte:head>

<div class="mx-auto max-w-screen-2xl space-y-4 px-4 py-5 sm:px-6">
	<div class="flex flex-wrap items-center justify-between gap-2">
		<div>
			<h1 class="text-xl font-bold text-slate-900 sm:text-2xl">Explorador geoestadístico INEI</h1>
			<p class="text-xs text-slate-600">
				Mapa vectorial PMTiles, gráficos Mosaic/uPlot/WebGL y tabla virtualizada sincronizados por
				<code class="rounded bg-slate-100 px-1 py-0.5 font-mono">UBIGEO</code>. Navega la jerarquía territorial o haz doble clic en el mapa.
			</p>
		</div>
	</div>

	<div class="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
		<div class="grid gap-3 md:grid-cols-3">
			<DatasetPicker
				datasets={datasetsQuery.data ?? FALLBACK_DATASETS}
				value={datasetId}
				onchange={(nextDs) => {
					void applyUrlPatch({
						dataset: nextDs,
						metric: metricId
					});
				}}
			/>
			<MetricPicker
				metrics={metricsQuery.data ?? []}
				value={metricId}
				{datasetId}
				onchange={(nextMetric) => {
					appUiState.activeChartPayload = null;
					void applyUrlPatch({ metric: nextMetric });
				}}
			/>
			<TerritorySearch
				{datasetId}
				onSelectCandidate={handleSelectTerritoryCandidate}
			/>
		</div>

		<MapHierarchyBar
			currentLevel={geoLevel}
			{scopeGeoId}
			scopeTerritory={scopeProfileQuery.data?.territory ?? null}
			ancestors={scopeProfileQuery.data?.ancestors ?? []}
			{dblClickMode}
			onSelectLevel={(nextLvl) => void applyUrlPatch(resolveLevelTransition(nextLvl, scopeGeoId))}
			onSelectScopeGeo={(gid, lvl) => {
				isolateScopeOnMap = true;
				void applyUrlPatch({ geo: gid, level: lvl });
			}}
			onChangeDblClickMode={(m) => (dblClickMode = m)}
		/>

		<ExplorerScopeBar
			{geoLevel}
			{nationalBannerValue}
			{scopeGeoId}
			{scopeLabel}
			{isolateScopeOnMap}
			selectedGeoIds={appUiState.selectedGeoIds}
			onToggleIsolate={() => (isolateScopeOnMap = !isolateScopeOnMap)}
			onOpenHero={(gid) => (heroGeoId = gid)}
			onClearScope={() => void applyUrlPatch({ geo: null })}
			onClearSelection={() => appUiState.clearSelection()}
		/>
	</div>

	{#if selectedCatalogDetail?.plain_explanation}
		<section
			aria-label="Lectura rápida para decidir"
			data-testid="explorer-citizen-summary"
			class="rounded-xl border border-teal-200 bg-teal-50/40 px-4 py-3 text-xs text-slate-800"
		>
			<div class="flex flex-wrap items-start justify-between gap-2">
				<div class="space-y-1">
					<p class="font-bold text-teal-950">Lectura rápida para decidir · {activeTitle}</p>
					<p class="leading-relaxed">{selectedCatalogDetail.plain_explanation}</p>
					{#if selectedCatalogDetail.decision_use_cases?.[0]}
						<p class="text-[11px] text-slate-700">
							<strong>Uso frecuente:</strong> {selectedCatalogDetail.decision_use_cases[0]}
						</p>
					{/if}
					{#if selectedCatalogDetail.interpretation_warnings?.[0]}
						<p class="text-[11px] text-amber-900">
							<strong>Cautela clave:</strong> {selectedCatalogDetail.interpretation_warnings[0]}
						</p>
					{/if}
				</div>
				<button
					type="button"
					onclick={() => (appUiState.quipubotOpen = true)}
					class="shrink-0 rounded-md bg-teal-900 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-teal-800"
				>
					Preguntar a QuipuBot
				</button>
			</div>
		</section>
	{/if}

	{#if classicJobProgress}
		<div role="status" class="rounded-xl border border-teal-200 bg-teal-50 px-3.5 py-2 text-xs text-teal-950">
			{classicJobProgress}
		</div>
	{/if}

	{#if activeQueryError}
		<div role="alert" class="rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-900">
			{formatApiErrorMessage(activeQueryError)}
		</div>
	{:else if isQueryLoading}
		<div role="status" class="rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs text-slate-600">
			Cargando observaciones oficiales INEI para {formatGeoLevelLabel(mapGeoLevel).toLowerCase()}…
		</div>
	{:else if unifiedRows.length === 0 && !isSubLevel}
		<ExplorerDataNotice
			datasetMeta={selectedDatasetMeta}
			{metricId}
			{scopeGeoId}
			onSwitchDataset={(nextDs) => void applyUrlPatch({ dataset: nextDs })}
			onSwitchMetric={(nextMetric) => void applyUrlPatch({ metric: nextMetric })}
			onClearScope={() => void applyUrlPatch({ geo: null })}
		/>
	{/if}

	{#if scopeKpiSummary}
		<ExplorerKpiStrip
			summary={scopeKpiSummary}
			{mapGeoLevel}
			{activeUnit}
			onSelectHighlight={(gid) => {
				appUiState.setSelection([gid]);
				appUiState.hoveredGeoId = gid;
			}}
		/>
	{/if}

	<ProvenanceBadge provenance={activeProvenance} compact={true} />

	<div class="grid gap-4 lg:grid-cols-[minmax(0,1.45fr)_minmax(320px,1fr)]">
		<div class="space-y-4">
			<GeoMap
				pmtilesFile={`${datasetId}.pmtiles`}
				geoLevel={mapGeoLevel}
				records={mapRecords}
				scale={activeScale}
				unit={activeUnit}
				valueLabel={activeTitle}
				selectedGeoIds={appUiState.selectedGeoIds}
				hoveredGeoId={appUiState.hoveredGeoId}
				isolatedGeoIds={mapIsolatedGeoIds}
				isolatedPrefix={mapIsolatedPrefix}
				focusBbox={scopeFocusBbox}
				doubleClickHint={dblClickMode === 'drill'
					? 'Doble clic para profundizar al siguiente nivel territorial'
					: 'Doble clic para ver ficha del territorio'}
				onSelectGeo={(gid, multi) => appUiState.toggleGeoSelection(gid, multi)}
				onDoubleClickGeo={handleExploreDoubleClick}
				onHoverGeo={(gid) => (appUiState.hoveredGeoId = gid)}
			/>
		</div>

		<ExplorerChartsPanel
			{activeTitle}
			{activeUnit}
			{scatterYLabel}
			{metricId}
			{activeScale}
			hasSuppressed={unifiedRows.some((r) => r.suppressed)}
			hasLowReliability={unifiedRows.some((r) => r.lowReliability)}
			{histogramBars}
			{scatterPoints}
		/>
	</div>

	<GeoTable
		rows={unifiedRows}
		unit={activeUnit}
		valueLabel={activeTitle}
		selectedGeoIds={appUiState.selectedGeoIds}
		hoveredGeoId={appUiState.hoveredGeoId}
		provenance={activeProvenance}
		rawArrowBuffer={
			metricId === 'agg_hogares_sobre_pob'
				? classicArrowQuery.data?.buffer ?? null
				: indicatorArrowQuery.data?.buffer ?? null
		}
		exportPrefix={`geoquipu_${datasetId}_${metricId}_${mapGeoLevel}`}
		onSelectRow={(gid, multi) => appUiState.toggleGeoSelection(gid, multi)}
		onHoverRow={(gid) => (appUiState.hoveredGeoId = gid)}
	/>

	<p class="text-[11px] text-slate-500 tabular-nums">
		Motor cliente activo: DuckDB-Wasm + Mosaic Coordinator · {formatIneiCount(unifiedRows.length)} unidades territoriales renderizadas sin pérdida de precisión en códigos UBIGEO.
	</p>

	{#if heroGeoId}
		<TerritoryHeroModal
			geoId={heroGeoId}
			initialDatasetId={datasetId === 'censo_2017' ? 'censo_2017' : 'censo_2025'}
			focusBbox={scopeFocusBbox}
			onExploreScope={(gid, lvl) => {
				isolateScopeOnMap = true;
				void applyUrlPatch({ geo: gid, level: lvl });
			}}
			onClose={() => (heroGeoId = null)}
		/>
	{/if}
</div>
