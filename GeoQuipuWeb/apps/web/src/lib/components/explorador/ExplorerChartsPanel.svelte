<script lang="ts">
	import type { ChoroplethScale } from '$lib/color/scales';
	import type { BarDatum } from '$lib/components/charts/UPlotChart.svelte';
	import UPlotChart from '$lib/components/charts/UPlotChart.svelte';
	import ReglScatterPlot from '$lib/components/charts/ReglScatterPlot.svelte';
	import type { ScatterDatum } from '$lib/components/charts/scatter-axes';
	import MapLegend from '$lib/components/map/MapLegend.svelte';
	import { appUiState } from '$lib/state/url-state.svelte';

	interface Props {
		activeTitle: string;
		activeUnit: string;
		scatterYLabel: string;
		metricId: string;
		activeScale: ChoroplethScale | null;
		hasSuppressed: boolean;
		hasLowReliability: boolean;
		histogramBars: ReadonlyArray<BarDatum>;
		scatterPoints: ReadonlyArray<ScatterDatum>;
	}

	let {
		activeTitle,
		activeUnit,
		scatterYLabel,
		metricId,
		activeScale,
		hasSuppressed,
		hasLowReliability,
		histogramBars,
		scatterPoints
	}: Props = $props();
</script>

<div class="space-y-4">
	<MapLegend
		title={activeTitle}
		scale={activeScale}
		unit={activeUnit}
		method={appUiState.classification}
		palette={appUiState.palette}
		nClasses={appUiState.nClasses}
		{hasSuppressed}
		{hasLowReliability}
		onMethodChange={(m) => (appUiState.classification = m)}
		onPaletteChange={(p) => (appUiState.palette = p)}
		onClassesChange={(n) => (appUiState.nClasses = n)}
	/>
	<UPlotChart
		title={appUiState.activeChartPayload?.title ?? 'Distribución por intervalos (Canvas 2D)'}
		subtitle={appUiState.activeChartPayload
			? 'Gráfico enviado por QuipuBot'
			: 'Haz clic en una barra para seleccionar sus unidades territoriales'}
		bars={histogramBars}
		unitLabel={appUiState.activeChartPayload ? '' : 'unid.'}
		onSelectBar={(bar) => {
			if (bar.geoIds?.length) appUiState.setSelection(bar.geoIds);
		}}
	/>
	<ReglScatterPlot
		title={`Población (log10) vs ${scatterYLabel} (WebGL GPU)`}
		xLabel="Población censada (escala log10)"
		yLabel={scatterYLabel}
		xIsLog10={true}
		yUnit={metricId === 'agg_pob_censada' ? 'count' : activeUnit}
		points={scatterPoints}
		selectedGeoIds={appUiState.selectedGeoIds}
		onSelectGeoIds={(ids) => appUiState.setSelection(ids)}
		onHoverGeoId={(gid) => (appUiState.hoveredGeoId = gid)}
	/>
</div>
