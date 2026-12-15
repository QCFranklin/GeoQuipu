<script lang="ts">
	import type { DatasetInfo } from '$lib/api/types';

	interface Props {
		datasets: ReadonlyArray<DatasetInfo>;
		value: string;
		label?: string;
		onchange: (datasetId: string) => void;
	}

	let {
		datasets,
		value,
		label = 'Operativo censal',
		onchange
	}: Props = $props();

	let visibleDatasets = $derived(datasets.filter((ds) => ds.dataset_kind !== 'encuesta'));
</script>

<label class="flex flex-col gap-1 text-xs">
	<span class="font-semibold text-slate-700">{label}</span>
	<select
		{value}
		onchange={(e) => onchange((e.currentTarget as HTMLSelectElement).value)}
		class="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs font-medium text-slate-900 shadow-2xs focus:border-teal-800 focus:outline-none sm:text-sm"
	>
		{#each visibleDatasets as ds (ds.dataset_id)}
			<option value={ds.dataset_id}>
				{ds.nombre_corto} ({ds.anio})
			</option>
		{/each}
	</select>
</label>
