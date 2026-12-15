<script lang="ts">
	import type { MetricSummaryItem } from '$lib/api/types';

	export interface OfficialAggregateOption {
		id: 'agg_pob_censada' | 'agg_hogares' | 'agg_viviendas_empadronadas' | 'agg_hogares_sobre_pob';
		label: string;
		unit: 'count' | 'ratio';
	}

	export const OFFICIAL_SERIES_OPTIONS: ReadonlyArray<OfficialAggregateOption> = [
		{ id: 'agg_pob_censada', label: 'Población censada oficial (INEI)', unit: 'count' },
		{ id: 'agg_hogares', label: 'Hogares censados oficiales (INEI)', unit: 'count' },
		{ id: 'agg_viviendas_empadronadas', label: 'Viviendas empadronadas oficiales (INEI)', unit: 'count' },
		{ id: 'agg_hogares_sobre_pob', label: 'Razón hogares / población (Stats API)', unit: 'ratio' }
	];

	interface Props {
		metrics: ReadonlyArray<MetricSummaryItem>;
		value: string;
		datasetId?: string;
		label?: string;
		disableNotComparable?: boolean;
		includeOfficialSeries?: boolean;
		onchange: (metricId: string) => void;
	}

	let {
		metrics,
		value,
		datasetId = undefined,
		label = 'Indicador o variable censal',
		disableNotComparable = false,
		includeOfficialSeries = true,
		onchange
	}: Props = $props();

	let searchFilter = $state('');

	let showOfficialSeries = $derived(includeOfficialSeries);

	let datasetMetrics = $derived.by(() => {
		if (!datasetId) return metrics;
		return metrics.filter(
			(m) => m.datasets_disponibles.length === 0 || m.datasets_disponibles.includes(datasetId)
		);
	});

	let filteredMetrics = $derived.by(() => {
		const q = searchFilter.trim().toLowerCase();
		if (!q) return datasetMetrics;
		return datasetMetrics.filter(
			(m) =>
				m.nombre.toLowerCase().includes(q) ||
				m.metric_id.toLowerCase().includes(q) ||
				m.domain.toLowerCase().includes(q) ||
				(m.sinonimos ?? []).some((s) => s.toLowerCase().includes(q))
		);
	});

	let selectedMetric = $derived(datasetMetrics.find((m) => m.metric_id === value) ?? null);
</script>

<div class="flex flex-col gap-1.5 text-xs">
	<div class="flex items-center justify-between gap-2">
		<label for="metric-picker-select" class="font-semibold text-slate-700">{label}</label>
		<input
			type="search"
			bind:value={searchFilter}
			placeholder={`Filtrar ${datasetMetrics.length || 30} indicadores…`}
			aria-label="Filtrar indicadores del catálogo"
			class="w-36 rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] text-slate-800 placeholder:text-slate-400 focus:border-teal-800 focus:outline-none"
		/>
	</div>

	<select
		id="metric-picker-select"
		{value}
		onchange={(e) => onchange((e.currentTarget as HTMLSelectElement).value)}
		class="rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs font-medium text-slate-900 shadow-2xs focus:border-teal-800 focus:outline-none sm:text-sm"
	>
		{#if showOfficialSeries}
			<optgroup label="Conteos oficiales publicados INEI">
				{#each OFFICIAL_SERIES_OPTIONS as opt (opt.id)}
					<option value={opt.id}>{opt.label}</option>
				{/each}
			</optgroup>
		{/if}

		<optgroup label={`Catálogo semántico (${filteredMetrics.length} indicadores)`}>
			{#if value && !value.startsWith('agg_') && !filteredMetrics.some((m) => m.metric_id === value)}
				<option {value} disabled>{value} (no disponible en {datasetId ?? 'este censo'})</option>
			{/if}
			{#each filteredMetrics as m (m.metric_id)}
				{@const blocked = disableNotComparable && m.comparabilidad === 'no_comparable'}
				<option value={m.metric_id} disabled={blocked}>
					{m.nombre_corto} [{m.domain}]
					{m.comparabilidad === 'homologada'
						? '· homologada'
						: m.comparabilidad === 'no_comparable'
							? '· NO comparable'
							: ''}
				</option>
			{/each}
		</optgroup>
	</select>

	{#if selectedMetric?.comparabilidad === 'no_comparable' && disableNotComparable}
		<p class="rounded border border-red-200 bg-red-50 px-2 py-1 text-[11px] text-red-900">
			Bloqueada para comparación: {selectedMetric.crosswalk_motivo ?? 'No homologable entre 2017 y 2025.'}
		</p>
	{/if}
</div>
