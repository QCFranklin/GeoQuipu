<script lang="ts">
	export interface ToolExecutionStep {
		tool_call_id: string;
		tool: string;
		status: 'running' | 'done' | 'blocked';
		args?: Record<string, unknown>;
	}

	interface Props {
		steps: ToolExecutionStep[];
	}

	let { steps }: Props = $props();

	const TOOL_LABELS: Record<string, string> = {
		resolve_territory: 'Resolver territorio (UBIGEO INEI)',
		list_catalog_metrics: 'Explorar catálogo de métricas',
		get_metric_details: 'Verificar definición y universo de métrica',
		query_census_indicator: 'Consultar indicador censal oficial',
		compare_intercensal: 'Comparar operativo intercensal armonizado',
		run_classic_stats: 'Calcular IC Wilson / Empirical Bayes',
		run_spatial_stats: 'Calcular autocorrelación espacial (Moran/LISA)',
		execute_safe_sql: 'Consulta SQL restringida'
	};

	function formatArgsSummary(args?: Record<string, unknown>): string {
		if (!args) return '';
		const parts: string[] = [];
		for (const key of [
			'query',
			'dataset_id',
			'metric_id',
			'geo_level',
			'operation',
			'dataset_a',
			'dataset_b'
		]) {
			const val = args[key];
			if (val !== undefined && val !== null && String(val).trim() !== '') {
				parts.push(`${key}=${String(val)}`);
			}
		}
		return parts.slice(0, 4).join(' · ');
	}
</script>

{#if steps.length > 0}
	<ul
		aria-label="Herramientas ejecutadas por QuipuBot"
		aria-live="polite"
		class="space-y-1.5"
	>
		{#each steps as step, idx (`${step.tool_call_id}-${idx}`)}
			{@const label = TOOL_LABELS[step.tool] ?? step.tool}
			{@const summary = formatArgsSummary(step.args)}
			<li
				class={`flex items-start gap-2 rounded-md border px-2.5 py-1.5 text-[11px] ${
					step.status === 'blocked'
						? 'border-amber-300 bg-amber-50 text-amber-950'
						: step.status === 'done'
							? 'border-emerald-200 bg-emerald-50/70 text-emerald-950'
							: 'border-teal-200 bg-teal-50/70 text-teal-950'
				}`}
			>
				<span
					aria-hidden="true"
					class={`mt-1 h-2 w-2 shrink-0 rounded-full ${
						step.status === 'blocked'
							? 'bg-amber-600'
							: step.status === 'done'
								? 'bg-emerald-600'
								: 'animate-pulse bg-teal-700'
					}`}
				></span>
				<div class="min-w-0 flex-1">
					<div class="flex flex-wrap items-center justify-between gap-1">
						<span class="font-semibold">{label}</span>
						<span class="font-mono text-[10px] opacity-75">
							{step.status === 'running'
								? 'Ejecutando…'
								: step.status === 'blocked'
									? 'Bloqueada por regla'
									: 'Verificada'}
						</span>
					</div>
					{#if summary}
						<p class="truncate font-mono text-[10px] opacity-80">{summary}</p>
					{/if}
				</div>
			</li>
		{/each}
	</ul>
{/if}
