<script lang="ts">
	import { resolve } from '$app/paths';
	import { SvelteSet } from 'svelte/reactivity';
	import type { ComparabilityLevel } from '$lib/api/types';
	import MethodologyFormulasSection from '$lib/components/metodologia/MethodologyFormulasSection.svelte';
	import MethodologyNotesGrid from '$lib/components/metodologia/MethodologyNotesGrid.svelte';
	import MethodologyReleaseStats from '$lib/components/metodologia/MethodologyReleaseStats.svelte';
	import { buildModeHref, type InternalResolveTarget } from '$lib/state/url-state.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let search = $state('');
	let domainFilter = $state<string>('ALL');
	let comparabilityFilter = $state<'ALL' | ComparabilityLevel>('ALL');

	let domains = $derived(Array.from(new SvelteSet(data.metrics.map((m) => m.domain))).sort());

	let filteredMetrics = $derived.by(() => {
		const q = search.trim().toLowerCase();
		return data.metrics.filter((m) => {
			if (domainFilter !== 'ALL' && m.domain !== domainFilter) return false;
			if (comparabilityFilter !== 'ALL' && m.comparabilidad !== comparabilityFilter) return false;
			if (!q) return true;
			return (
				m.nombre.toLowerCase().includes(q) ||
				m.nombre_corto.toLowerCase().includes(q) ||
				m.metric_id.toLowerCase().includes(q) ||
				m.descripcion.toLowerCase().includes(q) ||
				(m.plain_explanation?.toLowerCase().includes(q) ?? false) ||
				(m.sinonimos?.some((s) => s.toLowerCase().includes(q)) ?? false)
			);
		});
	});

	function comparabilityBadgeClass(c: ComparabilityLevel | null | undefined): string {
		if (c === 'exacta') return 'bg-emerald-50 text-emerald-900 border-emerald-200';
		if (c === 'homologada') return 'bg-amber-50 text-amber-900 border-amber-200';
		if (c === 'no_comparable') return 'bg-red-50 text-red-900 border-red-200';
		return 'bg-slate-100 text-slate-700 border-slate-200';
	}
</script>

<svelte:head>
	<title>Metodología y Catálogo Semántico · GeoQuipu</title>
</svelte:head>

<div class="mx-auto max-w-6xl space-y-8 px-4 py-6 sm:px-6">
	<header class="rounded-2xl border border-slate-200 bg-white p-6 shadow-2xs">
		<p class="text-xs font-semibold tracking-wider text-teal-800 uppercase">
			Diccionario metodológico certificado · Release {data.releaseId}
		</p>
		<h1 class="mt-1 text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
			Metodología estadística, fórmulas y catálogo semántico INEI
		</h1>
		<p class="mt-2 max-w-3xl text-sm text-slate-600">
			Documentación verificable del release <code class="font-mono text-xs">{data.releaseId}</code>:
			cifras reales censales 2017 ↔ 2025, formulación matemática LaTeX de estimadores clásicos y
			espaciales, universo de cada indicador y reglas de comparabilidad intercensal.
		</p>
		<nav aria-label="Secciones metodológicas" class="mt-4 flex flex-wrap gap-2 text-xs">
			<a href="#cobertura-release" class="rounded-full border border-slate-300 bg-slate-50 px-3 py-1 font-semibold text-slate-700 hover:bg-slate-100">
				1. Cifras y cobertura real
			</a>
			<a href="#formularios-latex" class="rounded-full border border-slate-300 bg-slate-50 px-3 py-1 font-semibold text-slate-700 hover:bg-slate-100">
				2. Fórmulas matemáticas (LaTeX)
			</a>
			<a href="#catalogo-metricas" class="rounded-full border border-slate-300 bg-slate-50 px-3 py-1 font-semibold text-slate-700 hover:bg-slate-100">
				3. Catálogo de {data.metrics.length} métricas
			</a>
			<a href="#notas-tecnicas" class="rounded-full border border-slate-300 bg-slate-50 px-3 py-1 font-semibold text-slate-700 hover:bg-slate-100">
				4. Notas técnicas del release
			</a>
		</nav>
	</header>

	<div id="cobertura-release">
		<MethodologyReleaseStats summary={data.summary} totalMetrics={data.metrics.length} />
	</div>

	<section aria-label="Operativos censales registrados" class="grid grid-cols-1 gap-4 md:grid-cols-2">
		{#each data.datasets as ds (ds.dataset_id)}
			<article class="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
				<div class="flex items-start justify-between gap-2">
					<div>
						<h2 class="text-base font-bold text-slate-900">{ds.nombre}</h2>
						<p class="text-xs text-slate-500">
							ID <code class="font-mono">{ds.dataset_id}</code> · Fecha de referencia: {ds.fecha_referencia}
						</p>
					</div>
					<span
						class="rounded-full border px-2.5 py-0.5 text-[11px] font-semibold {ds.microdata_status === 'complete' ||
						ds.microdata_status === 'ready'
							? 'border-emerald-200 bg-emerald-50 text-emerald-900'
							: 'border-amber-200 bg-amber-50 text-amber-900'}"
					>
						{ds.dataset_kind === 'encuesta'
							? 'Encuesta muestral (ENAHO)'
							: ds.microdata_status === 'complete'
								? 'Microdatos completos'
								: 'Agregados + release dev'}
					</span>
				</div>
				<p class="mt-2 text-xs text-slate-700">{ds.universo}</p>
				<p class="mt-2 text-[11px] text-slate-500">Citación oficial: {ds.citacion}</p>
			</article>
		{/each}
	</section>

	<div id="formularios-latex">
		<MethodologyFormulasSection />
	</div>

	<section id="catalogo-metricas" aria-label="Índice de métricas del catálogo semántico" class="space-y-4">
		<div class="flex flex-wrap items-end justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4">
			<div class="flex flex-wrap items-end gap-3">
				<label class="flex flex-col gap-1 text-xs">
					<span class="font-semibold text-slate-700">Buscar indicador</span>
					<input
						type="search"
						bind:value={search}
						placeholder="Ej. analfabetismo, agua, lengua…"
						class="w-60 rounded-lg border border-slate-300 px-3 py-1.5 text-xs focus:border-teal-800 focus:outline-none"
					/>
				</label>

				<label class="flex flex-col gap-1 text-xs">
					<span class="font-semibold text-slate-700">Dominio</span>
					<select
						bind:value={domainFilter}
						class="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
					>
						<option value="ALL">Todos los dominios ({domains.length})</option>
						{#each domains as d (d)}
							<option value={d}>{d}</option>
						{/each}
					</select>
				</label>

				<label class="flex flex-col gap-1 text-xs">
					<span class="font-semibold text-slate-700">Comparabilidad 2017↔2025</span>
					<select
						bind:value={comparabilityFilter}
						class="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
					>
						<option value="ALL">Todas ({data.metrics.length})</option>
						<option value="exacta">Exacta ({data.summary.comparability.exacta})</option>
						<option value="homologada">Homologada ({data.summary.comparability.homologada})</option>
						<option value="no_comparable">No comparable ({data.summary.comparability.no_comparable})</option>
					</select>
				</label>
			</div>

			<p class="text-xs font-medium text-slate-600">
				Mostrando <strong>{filteredMetrics.length}</strong> de {data.metrics.length} métricas
			</p>
		</div>

		<div class="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
			{#each filteredMetrics as m (m.metric_id)}
				{@const defaultDs = m.datasets_disponibles.includes('censo_2025')
					? 'censo_2025'
					: (m.datasets_disponibles[0] ?? 'censo_2017')}
				<article class="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-4 shadow-2xs transition hover:border-teal-700">
					<div>
						<div class="flex flex-wrap items-center justify-between gap-2">
							<span class="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-700">
								{m.domain} · {m.entity}
							</span>
							{#if m.comparabilidad}
								<span
									class="rounded-full border px-2 py-0.5 text-[10px] font-semibold {comparabilityBadgeClass(
										m.comparabilidad
									)}"
								>
									{m.comparabilidad}
								</span>
							{/if}
						</div>
						<h3 class="mt-2 text-sm font-bold text-slate-900">{m.nombre}</h3>
						<p class="mt-0.5 font-mono text-[11px] text-slate-500">{m.metric_id}</p>
						<p class="mt-2 line-clamp-3 text-xs text-slate-600">{m.descripcion}</p>
					</div>

					<div class="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2.5 text-xs">
						<a
							href={resolve(
								buildModeHref('/explorar', {
									dataset: defaultDs,
									metric: m.metric_id,
									level: 'departamento'
								}) as InternalResolveTarget
							)}
							class="text-[11px] font-medium text-slate-600 hover:text-teal-800 hover:underline"
						>
							Explorar datos
						</a>
						<a
							href={resolve(`/metodologia/metricas/${m.metric_id}` as InternalResolveTarget)}
							class="font-semibold text-teal-800 hover:underline"
						>
							Ver fórmula y ficha →
						</a>
					</div>
				</article>
			{/each}
		</div>
	</section>

	<div id="notas-tecnicas">
		<MethodologyNotesGrid notes={data.notes} />
	</div>
</div>
