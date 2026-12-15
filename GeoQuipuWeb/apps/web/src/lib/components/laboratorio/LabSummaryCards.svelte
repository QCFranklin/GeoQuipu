<script lang="ts">
	import type { LisaClusterCode } from '$lib/color/scales';
	import { formatDecimal, formatIneiCount, formatMetricValue } from '$lib/format';

	interface Props {
		spatialOp: 'moran_global' | 'lisa_local';
		classicOp: 'wilson_ci' | 'empirical_bayes';
		spatialSummary: Record<string, unknown> | null;
		classicSummary: Record<string, unknown> | null;
		lisaCounts: Record<LisaClusterCode, number>;
		weightsType: 'queen' | 'knn';
		knnK: number;
		permutations: number;
		classicUnit: string;
	}

	let {
		spatialOp,
		classicOp,
		spatialSummary,
		classicSummary,
		lisaCounts,
		weightsType,
		knnK,
		permutations,
		classicUnit
	}: Props = $props();

	function fmtClassicVal(v: unknown): string {
		if (typeof v !== 'number' || !Number.isFinite(v)) return '—';
		const scaled = classicUnit === 'percent' && v >= 0 && v <= 1 ? v * 100 : v;
		return formatMetricValue(scaled, classicUnit);
	}
</script>

<div class="space-y-2.5">
	{#if spatialSummary}
		<section aria-label="Resumen de estadísticos espaciales" class="grid grid-cols-2 gap-3 sm:grid-cols-4">
			{#if spatialOp === 'moran_global'}
				<div class="rounded-xl border border-slate-200 bg-white p-3">
					<p class="text-[11px] font-medium text-slate-500">I de Moran Global</p>
					<p class="mt-0.5 font-mono text-lg font-bold text-slate-900">
						{formatDecimal(Number(spatialSummary.moran_i ?? 0), 3)}
					</p>
				</div>
				<div class="rounded-xl border border-slate-200 bg-white p-3">
					<p class="text-[11px] font-medium text-slate-500">Valor-p / Z-score</p>
					<p class="mt-0.5 font-mono text-lg font-bold text-slate-900">
						{Number(spatialSummary.p_sim ?? spatialSummary.p_norm ?? 0) < 0.001
							? '< 0.001'
							: formatDecimal(Number(spatialSummary.p_sim ?? spatialSummary.p_norm ?? 0), 3)}
						{#if typeof spatialSummary.z_sim === 'number'}
							<span class="ml-1 text-xs font-medium text-slate-500">
								(z={formatDecimal(spatialSummary.z_sim, 2)})
							</span>
						{/if}
					</p>
				</div>
				<div class="rounded-xl border border-slate-200 bg-white p-3">
					<p class="text-[11px] font-medium text-slate-500">Unidades válidas</p>
					<p class="mt-0.5 font-mono text-lg font-bold text-slate-900">
						{formatIneiCount(Number(spatialSummary.n_valid ?? 0))}
					</p>
				</div>
				<div class="rounded-xl border border-slate-200 bg-white p-3">
					<p class="text-[11px] font-medium text-slate-500">Pesos / Islas</p>
					<p class="mt-0.5 font-mono text-sm font-bold text-slate-900">
						{weightsType === 'knn' ? `knn (k=${knnK})` : 'queen'} ·
						{String(spatialSummary.n_islands_initial ?? 0)} → {String(spatialSummary.n_islands_final ?? 0)}
					</p>
				</div>
			{:else}
				<div class="rounded-xl border border-slate-200 bg-white p-3">
					<p class="text-[11px] font-medium text-slate-500">Unidades significativas (FDR)</p>
					<p class="mt-0.5 font-mono text-lg font-bold text-slate-900">
						{String(spatialSummary.n_significant ?? 0)} / {String(spatialSummary.n_valid ?? 0)}
					</p>
				</div>
				<div class="rounded-xl border border-slate-200 bg-white p-3">
					<p class="text-[11px] font-medium text-slate-500">Clústeres HH / LL / HL / LH</p>
					<p class="mt-0.5 font-mono text-sm font-bold text-slate-900">
						<span class="text-red-700">{lisaCounts.HH}</span> /
						<span class="text-blue-700">{lisaCounts.LL}</span> /
						<span class="text-orange-700">{lisaCounts.HL}</span> /
						<span class="text-cyan-700">{lisaCounts.LH}</span>
					</p>
				</div>
				<div class="rounded-xl border border-slate-200 bg-white p-3">
					<p class="text-[11px] font-medium text-slate-500">Promedio I local</p>
					<p class="mt-0.5 font-mono text-lg font-bold text-slate-900">
						{formatDecimal(Number(spatialSummary.mean_local_i ?? 0), 3)}
					</p>
				</div>
				<div class="rounded-xl border border-slate-200 bg-white p-3">
					<p class="text-[11px] font-medium text-slate-500">Pesos / Permutaciones</p>
					<p class="mt-0.5 font-mono text-sm font-bold text-slate-900">
						{weightsType === 'knn' ? `knn (k=${knnK})` : `queen · ${String(spatialSummary.islands_policy ?? 'knn1')}`} · {String(spatialSummary.permutations ?? permutations)}
					</p>
				</div>
			{/if}
		</section>
	{/if}

	{#if classicSummary}
		<section
			aria-label="Resumen de inferencia clásica"
			class="grid grid-cols-2 gap-2.5 rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 text-xs sm:grid-cols-4"
		>
			<div>
				<span class="text-[11px] text-slate-500">
					{classicOp === 'empirical_bayes' ? 'Grupos de prior (Marshall)' : 'Estimación agrupada (Wilson)'}
				</span>
				<p class="font-mono font-semibold text-slate-900">
					{#if classicOp === 'empirical_bayes'}
						{formatIneiCount(Number(classicSummary.n_groups ?? 1))} {Number(classicSummary.n_groups ?? 1) === 1 ? 'ámbito' : 'departamentos'}
					{:else}
						{fmtClassicVal(classicSummary.pooled_estimate)}
						{#if typeof classicSummary.pooled_ci_low === 'number' && typeof classicSummary.pooled_ci_high === 'number'}
							<span class="text-[10px] font-normal text-slate-500">
								[{fmtClassicVal(classicSummary.pooled_ci_low)} ; {fmtClassicVal(classicSummary.pooled_ci_high)}]
							</span>
						{/if}
					{/if}
				</p>
			</div>
			<div>
				<span class="text-[11px] text-slate-500">Unidades válidas / suprimidas</span>
				<p class="font-mono font-semibold text-slate-900">
					{formatIneiCount(Number(classicSummary.n_valid ?? classicSummary.n_units ?? 0))}
					<span class="text-[11px] font-normal text-slate-500">
						({String(classicSummary.n_suppressed ?? 0)} sup.)
					</span>
				</p>
			</div>
			<div>
				<span class="text-[11px] text-slate-500">Baja confiabilidad (n &lt; 30)</span>
				<p class="font-mono font-semibold text-amber-900">
					{formatIneiCount(Number(classicSummary.n_low_reliability ?? 0))}
				</p>
			</div>
			<div>
				<span class="text-[11px] text-slate-500">
					{classicOp === 'empirical_bayes' ? 'Suavizamiento Bayesiano' : 'Confianza Wilson'}
				</span>
				<p class="font-mono font-semibold text-slate-900">
					{classicOp === 'empirical_bayes'
						? classicSummary.by_parent
							? 'Por departamento'
							: 'Nacional global'
						: `${Math.round(Number(classicSummary.confidence ?? 0.95) * 100)}%`}
				</p>
			</div>
		</section>
	{/if}
</div>
