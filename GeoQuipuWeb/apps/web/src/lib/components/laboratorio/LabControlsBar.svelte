<script lang="ts">
	import type { DatasetInfo, MetricSummaryItem } from '$lib/api/types';
	import DatasetPicker from '$lib/components/controls/DatasetPicker.svelte';
	import MetricPicker from '$lib/components/controls/MetricPicker.svelte';
	import type { LabLayerMode } from '$lib/laboratorio/lab-helpers';

	interface Props {
		datasets: ReadonlyArray<DatasetInfo>;
		metrics: ReadonlyArray<MetricSummaryItem>;
		datasetId: string;
		metricId: string;
		classicOp: 'wilson_ci' | 'empirical_bayes';
		spatialOp: 'moran_global' | 'lisa_local';
		weightsType: 'queen' | 'knn';
		knnK: number;
		fdrAlpha: number;
		permutations: number;
		layerMode: LabLayerMode;
		selectedCount: number;
		onDatasetChange: (ds: string) => void;
		onMetricChange: (metricId: string) => void;
		onClassicOpChange: (op: 'wilson_ci' | 'empirical_bayes') => void;
		onSpatialOpChange: (op: 'moran_global' | 'lisa_local') => void;
		onWeightsTypeChange: (w: 'queen' | 'knn') => void;
		onKnnKChange: (k: number) => void;
		onFdrAlphaChange: (alpha: number) => void;
		onPermutationsChange: (perm: number) => void;
		onLayerModeChange: (mode: LabLayerMode) => void;
		onClearSelection: () => void;
	}

	let {
		datasets,
		metrics,
		datasetId,
		metricId,
		classicOp,
		spatialOp,
		weightsType,
		knnK,
		fdrAlpha,
		permutations,
		layerMode,
		selectedCount,
		onDatasetChange,
		onMetricChange,
		onClassicOpChange,
		onSpatialOpChange,
		onWeightsTypeChange,
		onKnnKChange,
		onFdrAlphaChange,
		onPermutationsChange,
		onLayerModeChange,
		onClearSelection
	}: Props = $props();
</script>

<section class="grid grid-cols-1 gap-3 rounded-xl border border-slate-200 bg-white p-3.5 shadow-2xs md:grid-cols-12">
	<div class="md:col-span-3">
		<DatasetPicker {datasets} value={datasetId} onchange={onDatasetChange} />
	</div>
	<div class="md:col-span-4">
		<MetricPicker
			{metrics}
			value={metricId}
			{datasetId}
			includeOfficialSeries={true}
			onchange={onMetricChange}
		/>
	</div>

	<div class="flex flex-col gap-1 text-xs md:col-span-2">
		<label for="lab-classic-op" class="font-semibold text-slate-700">Método clásico</label>
		<select
			id="lab-classic-op"
			value={classicOp}
			onchange={(e) =>
				onClassicOpChange((e.currentTarget as HTMLSelectElement).value as 'wilson_ci' | 'empirical_bayes')}
			class="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs font-medium text-slate-900"
		>
			<option value="wilson_ci">Wilson CI (95%)</option>
			<option value="empirical_bayes">Bayes Empírico (Marshall)</option>
		</select>
	</div>

	<div class="flex flex-col gap-1 text-xs md:col-span-3">
		<label for="lab-spatial-op" class="font-semibold text-slate-700">Método espacial y pesos</label>
		<div class="flex gap-1.5">
			<select
				id="lab-spatial-op"
				value={spatialOp}
				onchange={(e) =>
					onSpatialOpChange((e.currentTarget as HTMLSelectElement).value as 'moran_global' | 'lisa_local')}
				class="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-2 py-2 text-xs font-medium text-slate-900"
			>
				<option value="lisa_local">LISA + FDR</option>
				<option value="moran_global">Moran I Global</option>
			</select>
			<select
				aria-label="Matriz de pesos espaciales"
				value={weightsType}
				onchange={(e) =>
					onWeightsTypeChange((e.currentTarget as HTMLSelectElement).value as 'queen' | 'knn')}
				class="rounded-lg border border-slate-300 bg-white px-2 py-2 text-xs text-slate-800"
			>
				<option value="queen">Queen (.gal)</option>
				<option value="knn">KNN (centroides)</option>
			</select>
		</div>
	</div>

	<div class="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2.5 text-xs md:col-span-12">
		<div class="flex flex-wrap items-center gap-2">
			<span class="font-semibold text-slate-700">Visualizar en mapa y tabla:</span>
			<div role="group" aria-label="Capa activa del laboratorio" class="inline-flex rounded-lg border border-slate-300 bg-slate-50 p-0.5">
				<button
					type="button"
					onclick={() => onLayerModeChange('spatial')}
					aria-pressed={layerMode === 'spatial'}
					class={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition-colors ${
						layerMode === 'spatial' ? 'bg-teal-900 text-white' : 'text-slate-700 hover:bg-slate-200/70'
					}`}
				>
					Espacial ({spatialOp === 'lisa_local' ? 'Clústeres LISA' : 'Moran z / valor'})
				</button>
				<button
					type="button"
					onclick={() => onLayerModeChange('classic')}
					aria-pressed={layerMode === 'classic'}
					class={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition-colors ${
						layerMode === 'classic' ? 'bg-teal-900 text-white' : 'text-slate-700 hover:bg-slate-200/70'
					}`}
				>
					Clásica ({classicOp === 'empirical_bayes' ? 'Bayes Empírico' : 'IC Wilson'})
				</button>
			</div>
			{#if selectedCount > 0}
				<span class="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-medium text-amber-950">
					{selectedCount} seleccionados
				</span>
				<button
					type="button"
					onclick={onClearSelection}
					class="rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] hover:bg-slate-100"
				>
					Limpiar selección
				</button>
			{/if}
		</div>

		<div class="flex flex-wrap items-center gap-3 text-[11px] text-slate-700">
			{#if weightsType === 'knn'}
				<label class="flex items-center gap-1">
					<span class="font-medium">Vecinos k:</span>
					<select
						value={String(knnK)}
						onchange={(e) => onKnnKChange(Number((e.currentTarget as HTMLSelectElement).value))}
						class="rounded border border-slate-300 bg-white px-1.5 py-0.5 text-[11px]"
					>
						<option value="4">4</option>
						<option value="6">6</option>
						<option value="8">8</option>
						<option value="12">12</option>
					</select>
				</label>
			{/if}
			{#if spatialOp === 'lisa_local'}
				<label class="flex items-center gap-1">
					<span class="font-medium">α FDR:</span>
					<select
						value={String(fdrAlpha)}
						onchange={(e) => onFdrAlphaChange(Number((e.currentTarget as HTMLSelectElement).value))}
						class="rounded border border-slate-300 bg-white px-1.5 py-0.5 text-[11px]"
					>
						<option value="0.01">0.01</option>
						<option value="0.05">0.05</option>
						<option value="0.1">0.10</option>
					</select>
				</label>
			{/if}
			<label class="flex items-center gap-1">
				<span class="font-medium">Permutaciones:</span>
				<select
					value={String(permutations)}
					onchange={(e) => onPermutationsChange(Number((e.currentTarget as HTMLSelectElement).value))}
					class="rounded border border-slate-300 bg-white px-1.5 py-0.5 text-[11px]"
				>
					<option value="199">199</option>
					<option value="499">499</option>
					<option value="999">999</option>
				</select>
			</label>
		</div>
	</div>
</section>
