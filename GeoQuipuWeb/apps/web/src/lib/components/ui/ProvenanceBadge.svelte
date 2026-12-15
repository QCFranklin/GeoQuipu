<script lang="ts">
	import type { AnalysisProvenance } from '$lib/api/types';

	interface Props {
		provenance: AnalysisProvenance | null;
		compact?: boolean;
	}

	let { provenance, compact = false }: Props = $props();
	let copied = $state(false);
	let expanded = $state(false);

	async function copyCitation(): Promise<void> {
		if (!provenance?.citation || typeof navigator === 'undefined' || !navigator.clipboard) return;
		await navigator.clipboard.writeText(provenance.citation);
		copied = true;
		setTimeout(() => {
			copied = false;
		}, 2000);
	}
</script>

{#if provenance}
	<aside
		aria-label="Procedencia metodológica del resultado"
		class="rounded-lg border border-slate-200 bg-slate-50/90 px-3 py-2 text-xs text-slate-700"
	>
		<div class="flex flex-wrap items-center justify-between gap-2">
			<div class="flex flex-wrap items-center gap-1.5">
				<span class="rounded bg-teal-900 px-1.5 py-0.5 font-semibold text-white">
					INEI · {provenance.source_table}
				</span>
				<span class="rounded border border-slate-300 bg-white px-1.5 py-0.5 font-mono text-[11px]">
					{provenance.comparison_dataset_id
						? `${provenance.dataset_id} ↔ ${provenance.comparison_dataset_id}`
						: provenance.dataset_id}
				</span>
				<span class="rounded border border-slate-300 bg-white px-1.5 py-0.5 text-slate-700">
					Métodos: {provenance.statistical_methods?.join(', ') || 'agregación oficial'}
				</span>
				<span class="text-slate-500">Release {provenance.release_id}</span>
				{#if provenance.random_seed !== null && provenance.random_seed !== undefined}
					<span class="font-mono text-slate-500">Semilla {provenance.random_seed}</span>
				{/if}
			</div>

			<div class="flex items-center gap-2">
				{#if provenance.citation}
					<button
						type="button"
						onclick={copyCitation}
						class="rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-teal-800"
					>
						{copied ? 'Cita copiada' : 'Copiar cita'}
					</button>
				{/if}
				{#if compact}
					<button
						type="button"
						onclick={() => (expanded = !expanded)}
						aria-expanded={expanded}
						class="font-medium text-teal-900 underline-offset-2 hover:underline"
					>
						{expanded ? 'Ocultar detalle' : 'Ver procedencia'}
					</button>
				{/if}
			</div>
		</div>

		{#if !compact || expanded}
			<p class="mt-1.5 text-slate-600 tabular-nums">
				<strong class="font-medium text-slate-800">Ámbito:</strong>
				{provenance.territory_scope} · Nivel <code>{provenance.geo_level}</code> · Válidas:
				<strong>{provenance.n_observations_valid}</strong>/{provenance.n_units} (suprimidas:
				{provenance.n_units_suppressed}) · {Math.round(provenance.execution_ms)} ms
			</p>
			{#if provenance.citation}
				<p class="mt-1 text-[11px] text-slate-500">{provenance.citation}</p>
			{/if}
			{#if provenance.warnings && provenance.warnings.length > 0}
				<ul class="mt-1.5 space-y-1 text-amber-900" aria-label="Advertencias estadísticas">
					{#each provenance.warnings as warning, idx (idx)}
						<li class="rounded border border-amber-300 bg-amber-50 px-2 py-1 text-[11px]">
							{warning}
						</li>
					{/each}
				</ul>
			{/if}
		{/if}
	</aside>
{/if}
