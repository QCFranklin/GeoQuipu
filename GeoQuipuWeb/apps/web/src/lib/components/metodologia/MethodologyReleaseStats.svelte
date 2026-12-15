<script lang="ts">
	import type { SsgMethodologySummary } from '$lib/server/ssg-data';
	import { formatDecimal, formatIneiCount } from '$lib/format';

	interface Props {
		summary: SsgMethodologySummary;
		totalMetrics: number;
	}

	let { summary, totalMetrics }: Props = $props();

	let c17 = $derived(summary.datasets['censo_2017']);
	let c25 = $derived(summary.datasets['censo_2025']);

	function pctGrowth(a: number | undefined, b: number | undefined): string {
		if (!a || !b) return '—';
		const g = ((b - a) / a) * 100;
		return `${g >= 0 ? '+' : ''}${formatDecimal(g, 1)}%`;
	}
</script>

<section aria-label="Cobertura real del release" class="space-y-4">
	<div class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
		<div class="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
			<p class="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">Población censada</p>
			<p class="mt-1 font-mono text-lg font-bold text-slate-900">
				{formatIneiCount(c25?.pobCensada ?? 0)}
			</p>
			<p class="mt-0.5 text-[11px] text-slate-600 tabular-nums">
				2017: {formatIneiCount(c17?.pobCensada ?? 0)} ({pctGrowth(c17?.pobCensada, c25?.pobCensada)})
			</p>
		</div>

		<div class="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
			<p class="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">Hogares y viviendas (2025)</p>
			<p class="mt-1 font-mono text-lg font-bold text-slate-900">
				{formatIneiCount(c25?.hogares ?? 0)} hog.
			</p>
			<p class="mt-0.5 text-[11px] text-slate-600 tabular-nums">
				{formatIneiCount(c25?.viviendas ?? 0)} viv. ({pctGrowth(c17?.viviendas, c25?.viviendas)} vs 2017)
			</p>
		</div>

		<div class="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
			<p class="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">Crosswalk UBIGEO 2017↔2025</p>
			<p class="mt-1 font-mono text-lg font-bold text-teal-900">1,871 unidades</p>
			<p class="mt-0.5 text-[11px] text-slate-600">
				1,896 vínculos: 1,684 sin cambio · 171 recodif. · 41 escisión
			</p>
		</div>

		<div class="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
			<p class="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">Catálogo semántico ({totalMetrics})</p>
			<p class="mt-1 font-mono text-sm font-bold text-slate-900">
				<span class="text-emerald-800">{summary.comparability.exacta} exactas</span> ·
				<span class="text-amber-800">{summary.comparability.homologada} homol.</span> ·
				<span class="text-rose-800">{summary.comparability.no_comparable} bloq.</span>
			</p>
			<p class="mt-0.5 text-[11px] text-slate-600">
				{summary.domains.length} dominios temáticos certificados
			</p>
		</div>
	</div>

	<div class="grid grid-cols-1 gap-4 lg:grid-cols-2">
		<div class="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
			<h3 class="text-sm font-bold text-slate-900">Cobertura territorial por nivel INEI</h3>
			<table class="mt-2.5 w-full border-collapse text-left text-xs tabular-nums">
				<thead class="border-b border-slate-200 bg-slate-50 text-slate-600">
					<tr>
						<th class="px-2.5 py-1.5 font-semibold">Nivel territorial</th>
						<th class="px-2.5 py-1.5 text-right font-semibold">Censo 2017</th>
						<th class="px-2.5 py-1.5 text-right font-semibold">Censo 2025</th>
						<th class="px-2.5 py-1.5 text-right font-semibold">Pesos .gal</th>
					</tr>
				</thead>
				<tbody class="divide-y divide-slate-100">
					<tr>
						<td class="px-2.5 py-1.5 font-medium text-slate-900">Departamento</td>
						<td class="px-2.5 py-1.5 text-right">{formatIneiCount(c17?.departamentos ?? 0)}</td>
						<td class="px-2.5 py-1.5 text-right">{formatIneiCount(c25?.departamentos ?? 0)}</td>
						<td class="px-2.5 py-1.5 text-right font-mono text-slate-600">queen + knn1</td>
					</tr>
					<tr>
						<td class="px-2.5 py-1.5 font-medium text-slate-900">Provincia</td>
						<td class="px-2.5 py-1.5 text-right">{formatIneiCount(c17?.provincias ?? 0)}</td>
						<td class="px-2.5 py-1.5 text-right">{formatIneiCount(c25?.provincias ?? 0)}</td>
						<td class="px-2.5 py-1.5 text-right font-mono text-slate-600">queen + knn1</td>
					</tr>
					<tr>
						<td class="px-2.5 py-1.5 font-medium text-slate-900">Distrito</td>
						<td class="px-2.5 py-1.5 text-right">{formatIneiCount(c17?.distritos ?? 0)}</td>
						<td class="px-2.5 py-1.5 text-right">{formatIneiCount(c25?.distritos ?? 0)}</td>
						<td class="px-2.5 py-1.5 text-right font-mono text-slate-600">queen + knn1</td>
					</tr>
				</tbody>
			</table>
		</div>

		<div class="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
			<h3 class="text-sm font-bold text-slate-900">Distribución de métricas por dominio</h3>
			<div class="mt-3 space-y-2">
				{#each summary.domains as item (item.domain)}
					{@const pct = totalMetrics > 0 ? Math.round((item.count / totalMetrics) * 100) : 0}
					<div class="flex items-center gap-2 text-xs">
						<span class="w-24 font-medium text-slate-700 capitalize">{item.domain}</span>
						<div class="h-2.5 flex-1 overflow-hidden rounded-full bg-slate-100">
							<div class="h-full rounded-full bg-teal-800" style={`width:${pct}%`}></div>
						</div>
						<span class="w-10 text-right font-mono text-[11px] font-semibold text-slate-700">
							{item.count}
						</span>
					</div>
				{/each}
			</div>
		</div>
	</div>
</section>
