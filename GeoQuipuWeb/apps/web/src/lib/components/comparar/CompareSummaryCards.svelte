<script lang="ts">
	import type { CompareSummaryStats } from '$lib/comparar/intercensal-helpers';
	import { formatDecimal, formatIneiCount } from '$lib/format';

	interface Props {
		summary: CompareSummaryStats;
		isOfficialSeries: boolean;
		onSelectHighlight: (geoId: string) => void;
	}

	let { summary, isOfficialSeries, onSelectHighlight }: Props = $props();

	function fmtDelta(v: number | null): string {
		if (v === null) return '—';
		const sign = v > 0 ? '+' : '';
		return `${sign}${formatDecimal(v, 1)}${isOfficialSeries ? '%' : ' p.p.'}`;
	}
</script>

<section aria-label="Resumen comparativo intercensal" class="grid grid-cols-2 gap-3 lg:grid-cols-4">
	<div class="rounded-xl border border-slate-200 bg-white p-3 shadow-2xs">
		<p class="text-[11px] font-medium text-slate-500">Operativo A ({summary.labelA})</p>
		<p class="mt-0.5 font-mono text-lg font-bold text-slate-900">{summary.summaryA}</p>
		<p class="text-[11px] text-slate-500">
			{formatIneiCount(summary.validCount)} / {formatIneiCount(summary.count)} unidades válidas
		</p>
	</div>

	<div class="rounded-xl border border-slate-200 bg-white p-3 shadow-2xs">
		<p class="text-[11px] font-medium text-slate-500">Operativo B ({summary.labelB})</p>
		<p class="mt-0.5 font-mono text-lg font-bold text-slate-900">{summary.summaryB}</p>
		<p class="text-[11px] text-slate-500">
			{isOfficialSeries ? 'Total o promedio del ámbito' : 'Promedio de unidades emparejadas'}
		</p>
	</div>

	<div class="rounded-xl border border-slate-200 bg-white p-3 shadow-2xs">
		<p class="text-[11px] font-medium text-slate-500">Variación mediana (Δ)</p>
		<p class="mt-0.5 font-mono text-lg font-bold text-teal-900">{summary.medianDelta}</p>
		{#if summary.medianCagr}
			<p class="text-[11px] text-slate-500">TCMA mediana: {summary.medianCagr}</p>
		{/if}
	</div>

	<div class="rounded-xl border border-slate-200 bg-white p-3 shadow-2xs">
		<p class="text-[11px] font-medium text-slate-500">Mayor avance / menor cambio</p>
		<div class="mt-0.5 space-y-0.5 text-xs">
			{#if summary.topGain}
				<button
					type="button"
					onclick={() => summary.topGain && onSelectHighlight(summary.topGain.geo_id)}
					class="flex w-full items-center justify-between gap-2 text-left hover:underline"
				>
					<span class="truncate font-semibold text-emerald-800">{summary.topGain.nombre}</span>
					<span class="shrink-0 font-mono font-bold text-emerald-800">
						{fmtDelta(summary.topGain.deltaDisplay)}
					</span>
				</button>
			{/if}
			{#if summary.topDecline}
				<button
					type="button"
					onclick={() => summary.topDecline && onSelectHighlight(summary.topDecline.geo_id)}
					class="flex w-full items-center justify-between gap-2 text-left hover:underline"
				>
					<span class="truncate font-medium text-rose-800">{summary.topDecline.nombre}</span>
					<span class="shrink-0 font-mono font-semibold text-rose-800">
						{fmtDelta(summary.topDecline.deltaDisplay)}
					</span>
				</button>
			{/if}
		</div>
	</div>
</section>
