<script lang="ts">
	import type { MetricSummaryItem, TerritoryMatch } from '$lib/api/types';
	import type { CrosswalkMode } from '$lib/state/url-state.svelte';
	import MetricPicker from './MetricPicker.svelte';
	import TerritorySearch from './TerritorySearch.svelte';

	export type CompareViewMode = 'lado_a_lado' | 'delta';

	interface Props {
		metrics: ReadonlyArray<MetricSummaryItem>;
		metricId: string;
		datasetA: string;
		datasetB: string;
		reversedDirection: boolean;
		isOfficialSeries: boolean;
		harmonizationMode: CrosswalkMode;
		weightCol: 'peso_poblacional' | 'peso_area';
		viewMode: CompareViewMode;
		scopeGeoId: string | null;
		scopeLabel: string | null;
		selectedCount: number;
		onMetricChange: (nextMetric: string) => void;
		onToggleReverse: () => void;
		onHarmonizationModeChange: (nextMode: CrosswalkMode) => void;
		onWeightColChange: (nextWeight: 'peso_poblacional' | 'peso_area') => void;
		onViewModeChange: (nextView: CompareViewMode) => void;
		onSelectScopeCandidate: (candidate: TerritoryMatch) => void;
		onClearScope: () => void;
		onClearSelection: () => void;
	}

	let {
		metrics,
		metricId,
		datasetA,
		datasetB,
		reversedDirection,
		isOfficialSeries,
		harmonizationMode,
		weightCol,
		viewMode,
		scopeGeoId,
		scopeLabel,
		selectedCount,
		onMetricChange,
		onToggleReverse,
		onHarmonizationModeChange,
		onWeightColChange,
		onViewModeChange,
		onSelectScopeCandidate,
		onClearScope,
		onClearSelection
	}: Props = $props();

	let leftLabel = $derived(reversedDirection ? datasetB : datasetA);
	let rightLabel = $derived(reversedDirection ? datasetA : datasetB);
</script>

<div class="grid grid-cols-1 gap-3 rounded-xl border border-slate-200 bg-white p-3.5 shadow-2xs md:grid-cols-12">
	<div class="md:col-span-5">
		<MetricPicker
			{metrics}
			value={metricId}
			label="Indicador o serie intercensal"
			disableNotComparable={false}
			includeOfficialSeries={true}
			onchange={onMetricChange}
		/>
	</div>

	<div class="flex flex-col gap-1 text-xs md:col-span-3">
		<span class="font-semibold text-slate-700">Sentido (A → B)</span>
		<div class="flex items-center gap-1.5 rounded-lg border border-slate-300 bg-slate-50 px-2.5 py-2 text-slate-800">
			<span class="font-mono font-semibold">{leftLabel === 'censo_2017' ? '2017' : '2025'}</span>
			<span aria-hidden="true">→</span>
			<span class="font-mono font-semibold">{rightLabel === 'censo_2025' ? '2025' : '2017'}</span>
			<button
				type="button"
				onclick={onToggleReverse}
				aria-pressed={reversedDirection}
				class="ml-auto rounded border border-slate-300 bg-white px-1.5 py-0.5 text-[10px] font-medium text-slate-700 hover:bg-slate-100"
				title="Invertir sentido de variación (Δ)"
			>
				Invertir
			</button>
		</div>
	</div>

	<div class="flex flex-col gap-1 text-xs md:col-span-2">
		<label for="compare-harm-mode" class="font-semibold text-slate-700">Fronteras</label>
		<select
			id="compare-harm-mode"
			value={harmonizationMode}
			onchange={(e) =>
				onHarmonizationModeChange((e.currentTarget as HTMLSelectElement).value as CrosswalkMode)}
			class="rounded-lg border border-slate-300 bg-white px-2 py-2 text-xs font-medium text-slate-900 focus:border-teal-800 focus:outline-none"
		>
			<option value="fronteras_constantes">Fronteras constantes (2017↔2025)</option>
			<option value="reasignacion_espacial">Reasignación a 2025 (crosswalk)</option>
		</select>
		{#if !isOfficialSeries && harmonizationMode === 'reasignacion_espacial'}
			<select
				aria-label="Ponderación del crosswalk"
				value={weightCol}
				onchange={(e) =>
					onWeightColChange(
						(e.currentTarget as HTMLSelectElement).value as 'peso_poblacional' | 'peso_area'
					)}
				class="mt-1 rounded border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] text-slate-700"
			>
				<option value="peso_poblacional">Peso poblacional</option>
				<option value="peso_area">Peso areal</option>
			</select>
		{/if}
	</div>

	<div class="flex flex-col gap-1 text-xs md:col-span-2">
		<span class="font-semibold text-slate-700">Vista de mapa</span>
		<div
			role="group"
			aria-label="Modo de visualización cartográfica"
			class="grid grid-cols-2 rounded-lg border border-slate-300 bg-slate-50 p-0.5"
		>
			<button
				type="button"
				onclick={() => onViewModeChange('lado_a_lado')}
				aria-pressed={viewMode === 'lado_a_lado'}
				class="rounded-md px-2 py-1.5 font-medium transition {viewMode === 'lado_a_lado'
					? 'bg-teal-800 text-white'
					: 'text-slate-700 hover:bg-white'}"
			>
				Lado a lado
			</button>
			<button
				type="button"
				onclick={() => onViewModeChange('delta')}
				aria-pressed={viewMode === 'delta'}
				class="rounded-md px-2 py-1.5 font-medium transition {viewMode === 'delta'
					? 'bg-teal-800 text-white'
					: 'text-slate-700 hover:bg-white'}"
			>
				Mapa Δ
			</button>
		</div>
	</div>

	<div class="flex flex-wrap items-end justify-between gap-3 border-t border-slate-100 pt-2.5 md:col-span-12">
		<div class="w-full sm:w-80">
			<TerritorySearch datasetId={datasetB} onSelectCandidate={onSelectScopeCandidate} />
		</div>
		<div class="flex flex-wrap items-center gap-2 text-xs">
			{#if scopeGeoId && scopeGeoId !== 'pais:PER'}
				<span class="rounded-full bg-teal-900/10 px-2.5 py-1 font-medium text-teal-950">
					Ámbito: {scopeLabel ?? scopeGeoId}
				</span>
				<button
					type="button"
					onclick={onClearScope}
					class="rounded border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium hover:bg-slate-100"
				>
					Quitar filtro ámbito
				</button>
			{/if}
			{#if selectedCount > 0}
				<span class="rounded-full bg-amber-100 px-2.5 py-1 font-medium text-amber-950">
					{selectedCount} seleccionados
				</span>
				<button
					type="button"
					onclick={onClearSelection}
					class="rounded border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium hover:bg-slate-100"
				>
					Limpiar selección
				</button>
			{/if}
		</div>
	</div>
</div>
