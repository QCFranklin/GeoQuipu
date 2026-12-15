<script lang="ts">
	import type { AnalysisProvenance } from '$lib/api/types';

	interface Props {
		provenance: AnalysisProvenance;
		simpleMode?: boolean;
	}

	let { provenance, simpleMode = false }: Props = $props();
	let expanded = $state(false);
	let copied = $state(false);

	const readableTrust = $derived.by(() => {
		const warnText = (provenance.warnings ?? []).join(' ').toLowerCase();
		if (
			warnText.includes('no confiable') ||
			warnText.includes('no comparable') ||
			provenance.n_units_suppressed > 0
		) {
			return {
				label: 'Censo INEI · Precaución',
				cls: 'border-rose-200 bg-rose-50 text-rose-900'
			};
		}
		if (
			warnText.includes('homologad') ||
			warnText.includes('referencial') ||
			warnText.includes('pocos casos')
		) {
			return {
				label: 'Dato censal · Con cautela',
				cls: 'border-amber-200 bg-amber-50 text-amber-950'
			};
		}
		return {
			label: 'Dato Censal Completo',
			cls: 'border-emerald-200 bg-emerald-50 text-emerald-950'
		};
	});

	const detailsId = $derived(
		`prov-${provenance.dataset_id}-${provenance.metric_id}-${provenance.geo_level}`.replace(
			/[^a-zA-Z0-9_-]/g,
			'-'
		)
	);

	async function copyCitation(): Promise<void> {
		if (!provenance.citation || typeof navigator === 'undefined' || !navigator.clipboard) return;
		await navigator.clipboard.writeText(provenance.citation);
		copied = true;
		setTimeout(() => {
			copied = false;
		}, 2000);
	}
</script>

<section
	aria-label="Procedencia de la respuesta"
	class="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-2 text-[11px] text-slate-700"
>
	<div class="flex flex-wrap items-center justify-between gap-1.5">
		<div class="flex flex-wrap items-center gap-1">
			<span class={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${readableTrust.cls}`}>
				{readableTrust.label}
			</span>
			{#if !simpleMode}
				<span class="rounded bg-teal-900 px-1.5 py-0.5 text-[10px] font-semibold text-white">
					INEI · {provenance.source_table}
				</span>
			{/if}
			<span class="rounded border border-slate-300 bg-white px-1.5 py-0.5 font-mono text-[10px]">
				{provenance.comparison_dataset_id
					? `${provenance.dataset_id} ↔ ${provenance.comparison_dataset_id}`
					: provenance.dataset_id}
			</span>
			{#if !simpleMode}
				<span class="rounded border border-slate-300 bg-white px-1.5 py-0.5 font-mono text-[10px]">
					{provenance.metric_id} (v{provenance.metric_version})
				</span>
			{/if}
		</div>

		<div class="flex items-center gap-2">
			{#if provenance.citation}
				<button
					type="button"
					onclick={copyCitation}
					class="rounded border border-slate-300 bg-white px-2 py-0.5 text-[10px] font-semibold text-slate-700 hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-teal-800"
				>
					{copied ? 'Cita copiada' : 'Copiar cita'}
				</button>
			{/if}
			<button
				type="button"
				onclick={() => (expanded = !expanded)}
				aria-expanded={expanded}
				aria-controls={detailsId}
				class="font-semibold text-teal-900 underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-teal-800"
			>
				{expanded ? 'Ocultar respaldo' : simpleMode ? 'Ver respaldo técnico' : 'Procedencia'}
			</button>
		</div>
	</div>

	{#if expanded}
		<div id={detailsId} class="mt-2 space-y-1.5 border-t border-slate-200 pt-2 text-[11px]">
			<p class="tabular-nums text-slate-600">
				<strong class="text-slate-800">Release:</strong> {provenance.release_id} ·
				<strong class="text-slate-800">Ámbito:</strong> {provenance.territory_scope} ·
				<strong class="text-slate-800">Nivel:</strong> <code>{provenance.geo_level}</code>
			</p>
			<p class="tabular-nums text-slate-600">
				<strong class="text-slate-800">Observaciones válidas:</strong>
				{provenance.n_observations_valid}/{provenance.n_units} (suprimidas:
				{provenance.n_units_suppressed}) · {Math.round(provenance.execution_ms)} ms
			</p>
			{#if provenance.statistical_methods && provenance.statistical_methods.length > 0}
				<p class="text-slate-600">
					<strong class="text-slate-800">Métodos:</strong>
					{provenance.statistical_methods.join(', ')}
				</p>
			{/if}
			{#if provenance.harmonization}
				<p class="text-slate-600">
					<strong class="text-slate-800">Armonización:</strong>
					<code>{provenance.harmonization.crosswalk_id}</code> ({provenance.harmonization.mode},
					comparabilidad: {provenance.harmonization.comparability})
				</p>
			{/if}
			{#if provenance.spatial_weights}
				<p class="text-slate-600">
					<strong class="text-slate-800">Pesos espaciales:</strong>
					{provenance.spatial_weights.type} · política islas: {provenance.spatial_weights
						.islands_policy}
					{#if provenance.spatial_weights.n_islands !== undefined}
						(islas iniciales: {provenance.spatial_weights.n_islands})
					{/if}
				</p>
			{/if}
			{#if provenance.citation}
				<p class="rounded bg-white px-2 py-1 text-[10px] text-slate-600">
					{provenance.citation}
				</p>
			{/if}
			{#if provenance.warnings && provenance.warnings.length > 0}
				<ul aria-label="Advertencias metodológicas" class="space-y-1 text-amber-950">
					{#each provenance.warnings as warn, idx (idx)}
						<li class="rounded border border-amber-300 bg-amber-50 px-2 py-1 text-[10px]">
							{warn}
						</li>
					{/each}
				</ul>
			{/if}
		</div>
	{/if}
</section>
