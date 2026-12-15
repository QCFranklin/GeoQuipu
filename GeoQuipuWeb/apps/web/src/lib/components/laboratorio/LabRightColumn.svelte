<script lang="ts">
	import type { AnalysisProvenance, GeoLevel } from '$lib/api/types';
	import { LISA_CLUSTER_COLORS } from '$lib/color/scales';
	import ReglScatterPlot from '$lib/components/charts/ReglScatterPlot.svelte';
	import type { ScatterDatum } from '$lib/components/charts/scatter-axes';
	import GeoTable, { type GeoTableRow } from '$lib/components/table/GeoTable.svelte';
	import type { LabLayerMode, LabScatterMode } from '$lib/laboratorio/lab-helpers';
	import { appUiState } from '$lib/state/url-state.svelte';

	interface Props {
		classicOp: 'wilson_ci' | 'empirical_bayes';
		spatialOp: 'moran_global' | 'lisa_local';
		layerMode: LabLayerMode;
		effectiveScatterMode: LabScatterMode;
		classicUnit: string;
		displayedUnit: string;
		datasetId: string;
		geoLevel: GeoLevel;
		scatterPoints: ReadonlyArray<ScatterDatum>;
		tableRows: ReadonlyArray<GeoTableRow>;
		activeProvenance: AnalysisProvenance | null;
		rawArrowBuffer: ArrayBuffer | null;
		onSelectScatterMode: (mode: LabScatterMode) => void;
	}

	let {
		classicOp,
		spatialOp,
		layerMode,
		effectiveScatterMode,
		classicUnit,
		displayedUnit,
		datasetId,
		geoLevel,
		scatterPoints,
		tableRows,
		activeProvenance,
		rawArrowBuffer,
		onSelectScatterMode
	}: Props = $props();
</script>

<div class="space-y-4 lg:col-span-5">
	{#if classicOp === 'empirical_bayes'}
		<div class="flex items-center justify-between rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[11px]">
			<span class="font-semibold text-slate-700">Gráfico activo:</span>
			<div class="inline-flex gap-1">
				<button
					type="button"
					onclick={() => onSelectScatterMode('moran')}
					class={`rounded px-2 py-0.5 font-medium ${
						effectiveScatterMode === 'moran' ? 'bg-teal-900 text-white' : 'bg-slate-100 text-slate-700'
					}`}
				>
					Moran (z vs Wz)
				</button>
				<button
					type="button"
					onclick={() => onSelectScatterMode('eb_shrinkage')}
					class={`rounded px-2 py-0.5 font-medium ${
						effectiveScatterMode === 'eb_shrinkage' ? 'bg-teal-900 text-white' : 'bg-slate-100 text-slate-700'
					}`}
				>
					Cruda vs Bayes Empírico
				</button>
			</div>
		</div>
	{/if}

	<ReglScatterPlot
		title={effectiveScatterMode === 'eb_shrinkage'
			? 'Contracción Bayesiana (Cruda vs Bayes Empírico)'
			: 'Diagrama de dispersión de Moran (z vs Wz)'}
		xLabel={effectiveScatterMode === 'eb_shrinkage' ? 'Tasa observada cruda' : 'Valor estandarizado (z)'}
		yLabel={effectiveScatterMode === 'eb_shrinkage' ? 'Tasa suavizada Bayes Empírico' : 'Rezago espacial (Wz)'}
		xUnit={effectiveScatterMode === 'eb_shrinkage' ? classicUnit : 'number'}
		yUnit={effectiveScatterMode === 'eb_shrinkage' ? classicUnit : 'number'}
		points={scatterPoints}
		paletteColors={effectiveScatterMode === 'eb_shrinkage'
			? ['#0f4c5c', '#c81e1e', '#1d4ed8', '#d97706']
			: [
					LISA_CLUSTER_COLORS.NS,
					LISA_CLUSTER_COLORS.HH,
					LISA_CLUSTER_COLORS.LL,
					LISA_CLUSTER_COLORS.HL,
					LISA_CLUSTER_COLORS.LH,
					'#0f766e'
				]}
		selectedGeoIds={appUiState.selectedGeoIds}
		showQuadrantAxes={effectiveScatterMode === 'moran'}
		heightPx={300}
		onSelectGeoIds={(gids) => appUiState.setSelection(gids)}
		onHoverGeoId={(gid) => (appUiState.hoveredGeoId = gid)}
	/>

	<GeoTable
		rows={tableRows}
		valueLabel={layerMode === 'classic'
			? classicOp === 'empirical_bayes'
				? 'Bayes Emp.'
				: 'Wilson CI'
			: spatialOp === 'lisa_local'
				? 'Valor / LISA'
				: 'Valor'}
		unit={displayedUnit}
		selectedGeoIds={appUiState.selectedGeoIds}
		hoveredGeoId={appUiState.hoveredGeoId}
		provenance={activeProvenance}
		{rawArrowBuffer}
		exportPrefix={`geoquipu_lab_${datasetId}_${geoLevel}`}
		onSelectRow={(gid, multi) => appUiState.toggleGeoSelection(gid, multi)}
		onHoverRow={(gid) => (appUiState.hoveredGeoId = gid)}
	/>
</div>
