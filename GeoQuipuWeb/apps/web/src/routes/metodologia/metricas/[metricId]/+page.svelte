<script lang="ts">
	import { resolve } from '$app/paths';
	import MethodologyNotesGrid from '$lib/components/metodologia/MethodologyNotesGrid.svelte';
	import MetricLivePreview from '$lib/components/metodologia/MetricLivePreview.svelte';
	import MathFormula from '$lib/components/ui/MathFormula.svelte';
	import { formatDatasetLabel } from '$lib/format';
	import { buildMetricLatex } from '$lib/math/latex-to-mathml';
	import { buildModeHref, type InternalResolveTarget } from '$lib/state/url-state.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	let detail = $derived(data.detail);
	let availableDatasetIds = $derived(detail.datasets.filter((d) => d.disponible).map((d) => d.dataset_id));
	let firstAvailableDataset = $derived(availableDatasetIds[0] ?? 'censo_2017');
</script>

<svelte:head>
	<title>{detail.nombre} · Metodología GeoQuipu</title>
</svelte:head>

<div class="mx-auto max-w-4xl space-y-6 px-4 py-6 sm:px-6">
	<nav aria-label="Migas de pan" class="flex items-center gap-1.5 text-xs text-slate-600">
		<a href={resolve('/')} class="text-teal-800 hover:underline">Inicio</a>
		<span>/</span>
		<a href={resolve('/metodologia')} class="text-teal-800 hover:underline">Metodología</a>
		<span>/</span>
		<span class="font-mono font-semibold text-slate-900">{detail.metric_id}</span>
	</nav>

	<header class="rounded-2xl border border-slate-200 bg-white p-6 shadow-2xs">
		<div class="flex flex-wrap items-start justify-between gap-4">
			<div>
				<div class="flex flex-wrap items-center gap-2 text-xs">
					<span class="rounded bg-slate-100 px-2 py-0.5 font-semibold text-slate-700">
						{detail.domain} · {detail.entity}
					</span>
					<span class="rounded bg-teal-50 px-2 py-0.5 font-mono text-teal-900">
						v{detail.version} · {detail.type}
					</span>
					{#if detail.comparabilidad}
						<span class="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 font-semibold text-slate-800">
							Comparabilidad: {detail.comparabilidad}
						</span>
					{/if}
				</div>
				<h1 class="mt-2 text-2xl font-bold text-slate-900">{detail.nombre}</h1>
				<p class="mt-1 font-mono text-xs text-slate-500">{detail.metric_id}</p>
				<p class="mt-3 text-sm text-slate-700">{detail.descripcion}</p>
			</div>

			<div class="flex shrink-0 flex-col gap-2">
				<a
					href={resolve(
						buildModeHref('/explorar', {
							dataset: firstAvailableDataset,
							metric: detail.metric_id,
							level: 'departamento'
						}) as InternalResolveTarget
					)}
					class="rounded-lg bg-teal-800 px-3.5 py-2 text-center text-xs font-semibold text-white hover:bg-teal-900"
				>
					Abrir en Explorador
				</a>
				{#if detail.comparabilidad && detail.comparabilidad !== 'no_comparable'}
					<a
						href={resolve(
							buildModeHref('/comparar', {
								dataset: 'censo_2017',
								metric: detail.metric_id,
								level: 'departamento'
							}) as InternalResolveTarget
						)}
						class="rounded-lg border border-slate-300 bg-white px-3.5 py-1.5 text-center text-xs font-semibold text-slate-800 hover:bg-slate-50"
					>
						Comparar 2017 ↔ 2025
					</a>
				{/if}
			</div>
		</div>

		{#if detail.advertencia_comparabilidad || detail.crosswalk_motivo}
			<div class="mt-4 rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-950">
				<strong>Regla intercensal:</strong>
				{detail.advertencia_comparabilidad ?? detail.crosswalk_motivo}
			</div>
		{/if}
	</header>

	{#if detail.plain_explanation || detail.decision_use_cases?.length || detail.interpretation_warnings?.length}
		<section
			aria-label="Lectura sencilla y uso para decisiones"
			class="rounded-2xl border border-teal-200 bg-teal-50/40 p-5 shadow-2xs"
		>
			<h2 class="text-sm font-bold text-teal-950">En palabras simples y cómo usarlo</h2>
			{#if detail.plain_explanation}
				<p class="mt-1.5 text-sm leading-relaxed text-slate-800">{detail.plain_explanation}</p>
			{/if}
			{#if detail.decision_use_cases?.length}
				<div class="mt-3">
					<p class="text-xs font-semibold text-slate-800">Sirve para decidir:</p>
					<ul class="mt-1 list-disc space-y-1 pl-4 text-xs text-slate-700">
						{#each detail.decision_use_cases as useCase (useCase)}
							<li>{useCase}</li>
						{/each}
					</ul>
				</div>
			{/if}
			{#if detail.interpretation_warnings?.length}
				<div class="mt-3 rounded-lg border border-amber-200 bg-white/80 p-3">
					<p class="text-xs font-semibold text-amber-950">Ten en cuenta al interpretar:</p>
					<ul class="mt-1 list-disc space-y-1 pl-4 text-xs text-amber-900">
						{#each detail.interpretation_warnings as warn (warn)}
							<li>{warn}</li>
						{/each}
					</ul>
				</div>
			{/if}
			{#if detail.sinonimos?.length}
				<p class="mt-3 text-[11px] text-slate-600">
					<strong>Términos relacionados:</strong> {detail.sinonimos.join(' · ')}
				</p>
			{/if}
		</section>
	{/if}

	<MetricLivePreview
		metricId={detail.metric_id}
		unit={detail.unit}
		availableDatasets={availableDatasetIds}
	/>

	<section aria-label="Definición técnica por operativo" class="space-y-4">
		<h2 class="text-lg font-bold text-slate-900">Formulación matemática y especificación por operativo</h2>
		{#each detail.datasets as ds (ds.dataset_id)}
			{@const formula = buildMetricLatex({
				metricId: detail.metric_id,
				type: detail.type,
				displayMultiplier: detail.display_multiplier,
				numeratorSql: ds.numerator_sql,
				denominatorSql: ds.denominator_sql
			})}
			<article class="rounded-xl border border-slate-200 bg-white p-5 shadow-2xs">
				<div class="flex items-center justify-between">
					<h3 class="font-mono text-sm font-bold text-slate-900">
						{formatDatasetLabel(ds.dataset_id)} ({ds.dataset_id})
					</h3>
					<span
						class="rounded-full px-2.5 py-0.5 text-[11px] font-semibold {ds.disponible
							? 'bg-emerald-50 text-emerald-900'
							: 'bg-red-50 text-red-900'}"
					>
						{ds.disponible ? 'Disponible' : 'No disponible'}
					</span>
				</div>

				{#if !ds.disponible}
					<p class="mt-2 text-xs text-red-800">{ds.motivo_no_disponible ?? 'Sin soporte en este operativo.'}</p>
				{:else}
					{#if ds.universo_descripcion}
						<p class="mt-2 text-xs text-slate-700">
							<strong>Universo U:</strong> {ds.universo_descripcion}
						</p>
					{/if}
					{#if ds.niveles_habilitados?.length}
						<p class="mt-1 text-xs text-slate-600">
							<strong>Niveles geográficos:</strong> {ds.niveles_habilitados.join(', ')}
						</p>
					{/if}

					<div class="mt-3">
						<MathFormula
							latex={formula.mainLatex}
							label="Ecuación del estimador"
							caption={detail.type === 'proportion'
								? `Proporción ponderada multiplicada por ${detail.display_multiplier} con intervalo de confianza de Wilson al 95%.`
								: `Razón agregada en ${detail.unit}.`}
						/>
					</div>

					{#if formula.numCondition || formula.denCondition}
						<div class="mt-2.5 grid grid-cols-1 gap-2 rounded-lg border border-slate-200 bg-slate-50/70 p-3 text-xs sm:grid-cols-2">
							{#if formula.numCondition}
								<div>
									<span class="font-semibold text-slate-600">Evento numerador Aᵢ:</span>
									<p class="mt-0.5 font-mono text-[11px] text-slate-900">{formula.numCondition}</p>
								</div>
							{/if}
							{#if formula.denCondition}
								<div>
									<span class="font-semibold text-slate-600">Dominio denominador Dᵢ:</span>
									<p class="mt-0.5 font-mono text-[11px] text-slate-900">{formula.denCondition}</p>
								</div>
							{/if}
						</div>
					{/if}

					<details class="mt-2.5 text-xs text-slate-600">
						<summary class="cursor-pointer font-medium text-teal-800 hover:underline">
							Ver predicado SQL compilado (ClickHouse)
						</summary>
						<dl class="mt-2 grid grid-cols-1 gap-2 rounded-lg bg-slate-900 p-3 font-mono text-[11px] text-slate-100">
							{#if ds.universe_sql}
								<div>
									<dt class="text-teal-300">WHERE (universo)</dt>
									<dd class="mt-0.5 break-all">{ds.universe_sql}</dd>
								</div>
							{/if}
							{#if ds.numerator_sql}
								<div>
									<dt class="text-teal-300">Numerador SQL</dt>
									<dd class="mt-0.5 break-all">{ds.numerator_sql}</dd>
								</div>
							{/if}
							{#if ds.denominator_sql}
								<div>
									<dt class="text-teal-300">Denominador SQL</dt>
									<dd class="mt-0.5 break-all">{ds.denominator_sql}</dd>
								</div>
							{/if}
						</dl>
					</details>
				{/if}
			</article>
		{/each}
	</section>

	{#if Object.keys(detail.notas_markdown).length > 0}
		<MethodologyNotesGrid notes={detail.notas_markdown} title="Notas metodológicas vinculadas" />
	{/if}
</div>
