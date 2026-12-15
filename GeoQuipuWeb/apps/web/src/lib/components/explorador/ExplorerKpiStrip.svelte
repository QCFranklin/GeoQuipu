<script lang="ts">
	import type { GeoLevel } from '$lib/api/types';
	import type { ExplorerKpiSummary } from '$lib/explorador/explorer-helpers';
	import { formatGeoLevelLabel, formatIneiCount, formatMetricValue } from '$lib/format';

	interface Props {
		summary: ExplorerKpiSummary;
		mapGeoLevel: GeoLevel;
		activeUnit: string;
		onSelectHighlight: (geoId: string) => void;
	}

	let { summary, mapGeoLevel, activeUnit, onSelectHighlight }: Props = $props();
</script>

<section aria-label="Resumen estadístico del ámbito" class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
	<div class="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-2xs">
		<p class="text-[11px] font-medium text-slate-500">Unidades en vista</p>
		<p class="mt-0.5 text-lg font-bold text-slate-900 tabular-nums">
			{formatIneiCount(summary.count)} ({formatGeoLevelLabel(mapGeoLevel)})
		</p>
		{#if summary.suppressedCount > 0 || summary.lowRelCount > 0}
			<p class="text-[11px] text-amber-800">
				{summary.suppressedCount} suprimidas · {summary.lowRelCount} con n &lt; 30
			</p>
		{/if}
	</div>

	<div class="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-2xs">
		<p class="text-[11px] font-medium text-slate-500">{summary.aggregateLabel}</p>
		<p class="mt-0.5 text-lg font-bold text-[#0E4F5A] tabular-nums">{summary.aggregateValue}</p>
	</div>

	<button
		type="button"
		onclick={() => onSelectHighlight(summary.highest.geo_id)}
		class="rounded-xl border border-slate-200 bg-white px-4 py-3 text-left shadow-2xs transition hover:border-teal-700 hover:bg-teal-50/40"
	>
		<p class="text-[11px] font-medium text-slate-500">Mayor valor en vista</p>
		<p class="mt-0.5 truncate text-sm font-bold text-slate-900 tabular-nums">
			{summary.highest.nombre}: {formatMetricValue(summary.highest.value, activeUnit)}
		</p>
	</button>

	<button
		type="button"
		onclick={() => onSelectHighlight(summary.lowest.geo_id)}
		class="rounded-xl border border-slate-200 bg-white px-4 py-3 text-left shadow-2xs transition hover:border-teal-700 hover:bg-teal-50/40"
	>
		<p class="text-[11px] font-medium text-slate-500">Menor valor en vista</p>
		<p class="mt-0.5 truncate text-sm font-bold text-slate-900 tabular-nums">
			{summary.lowest.nombre}: {formatMetricValue(summary.lowest.value, activeUnit)}
		</p>
	</button>
</section>
