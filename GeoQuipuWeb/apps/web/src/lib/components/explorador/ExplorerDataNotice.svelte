<script lang="ts">
	import type { DatasetInfo } from '$lib/api/types';

	interface Props {
		datasetMeta: DatasetInfo | null;
		metricId: string;
		scopeGeoId: string | null;
		onSwitchDataset: (datasetId: string) => void;
		onSwitchMetric: (metricId: string) => void;
		onClearScope: () => void;
	}

	let {
		datasetMeta,
		metricId,
		scopeGeoId,
		onSwitchDataset,
		onSwitchMetric,
		onClearScope
	}: Props = $props();

	let isPendingBundle = $derived(
		datasetMeta?.microdata_status === 'pending_offline_bundle' && !metricId.startsWith('agg_')
	);
</script>

<div role="status" class="rounded-xl border border-amber-300 bg-amber-50 p-3.5 text-xs text-amber-950">
	{#if isPendingBundle}
		<p class="font-semibold">
			{datasetMeta?.nombre_corto ?? 'Censo 2025'} aún no cuenta con microdatos nominales publicados.
		</p>
		<p class="mt-0.5 text-amber-900">
			Solo los conteos oficiales agregados INEI están disponibles para {datasetMeta?.nombre_corto ?? 'este operativo'}. Para explorar indicadores del catálogo semántico, cambia a <strong>Censo 2017</strong> o selecciona <strong>Población censada oficial</strong>.
		</p>
		<div class="mt-2.5 flex flex-wrap gap-2">
			<button
				type="button"
				onclick={() => onSwitchDataset('censo_2017')}
				class="rounded-md bg-teal-900 px-3 py-1.5 font-semibold text-white hover:bg-teal-950"
			>
				Ver indicador en Censo 2017
			</button>
			<button
				type="button"
				onclick={() => onSwitchMetric('agg_pob_censada')}
				class="rounded-md border border-amber-700 bg-white px-3 py-1.5 font-semibold text-amber-950 hover:bg-amber-100"
			>
				Ver Población censada ({datasetMeta?.anio ?? 2025})
			</button>
		</div>
	{:else}
		<p class="font-semibold">Sin registros para la combinación de filtros actual.</p>
		<p class="mt-0.5 text-amber-900">
			Verifica el nivel territorial o limpia el filtro de ámbito activo para visualizar todas las unidades disponibles.
		</p>
		{#if scopeGeoId}
			<button
				type="button"
				onclick={onClearScope}
				class="mt-2 rounded-md border border-amber-700 bg-white px-3 py-1 font-semibold text-amber-950 hover:bg-amber-100"
			>
				Quitar filtro de ámbito
			</button>
		{/if}
	{/if}
</div>
