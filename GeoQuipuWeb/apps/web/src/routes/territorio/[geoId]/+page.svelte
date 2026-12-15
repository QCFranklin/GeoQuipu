<script lang="ts">
	import { browser } from '$app/environment';
	import { resolve } from '$app/paths';
	import { createQuery } from '@tanstack/svelte-query';
	import { createGeoQuipuClient } from '$lib/api/query-client';
	import type { AnalysisProvenance, GeoLevel } from '$lib/api/types';
	import PyramidSvg, { type PyramidBarItem } from '$lib/components/charts/PyramidSvg.svelte';
	import type { MapFeatureDatum } from '$lib/components/map/map-labels';
	import ProvenanceBadge from '$lib/components/ui/ProvenanceBadge.svelte';
	import { buildChoroplethScale } from '$lib/color/scales';
	import { formatDecimal, formatGeoLevelLabel, formatIneiCount, formatMetricValue } from '$lib/format';
	import {
		buildModeHref,
		buildTerritoryHref,
		type InternalResolveTarget
	} from '$lib/state/url-state.svelte';
	import type { Component } from 'svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	const api = createGeoQuipuClient();

	const regionalBriefQuery = createQuery(() => ({
		queryKey: ['territory-decision-brief', data.profile.geoId],
		enabled: browser,
		retry: false,
		staleTime: 300_000,
		queryFn: () =>
			api.buildDecisionBrief({
				focus_geo_id: data.profile.geoId,
				dataset_id: 'censo_2025',
				compare_dataset_id: 'censo_2017',
				metric_ids: []
			})
	}));

	let selectedDataset = $derived<'censo_2025' | 'censo_2017'>(
		data.profile.datasetId === 'censo_2017' ? 'censo_2017' : 'censo_2025'
	);

	let activeEntry = $derived(
		data.profile.comparisonEntries[selectedDataset] ?? data.profile.entry
	);
	let entry2017 = $derived(data.profile.comparisonEntries.censo_2017 ?? null);
	let entry2025 = $derived(data.profile.comparisonEntries.censo_2025 ?? null);

	function calcDeltaPct(a: number | null | undefined, b: number | null | undefined): number | null {
		if (a === null || a === undefined || b === null || b === undefined || a <= 0) return null;
		return ((b - a) / a) * 100;
	}

	let pobDeltaPct = $derived(calcDeltaPct(entry2017?.pob_censada, entry2025?.pob_censada));
	let hogaresDeltaPct = $derived(calcDeltaPct(entry2017?.hogares, entry2025?.hogares));
	let viviendasDeltaPct = $derived(
		calcDeltaPct(entry2017?.viviendas_empadronadas, entry2025?.viviendas_empadronadas)
	);

	let shareOfDept = $derived.by(() => {
		const deptPob = data.profile.departmentalRef?.pob_censada;
		const selfPob = activeEntry.pob_censada;
		if (!deptPob || !selfPob || deptPob <= 0 || data.profile.entry.geo_level === 'departamento') {
			return null;
		}
		return (selfPob / deptPob) * 100;
	});

	let shareOfPeru = $derived.by(() => {
		const natPob = data.profile.nationalRef?.pob_censada;
		const selfPob = activeEntry.pob_censada;
		if (!natPob || !selfPob || natPob <= 0 || data.profile.entry.geo_level === 'pais') {
			return null;
		}
		return (selfPob / natPob) * 100;
	});

	let intercensalBars = $derived<PyramidBarItem[]>([
		{
			label: 'Población censada',
			valueA: entry2025?.pob_censada ?? null,
			valueB: entry2017?.pob_censada ?? null,
			unit: 'count'
		},
		{
			label: 'Hogares censados',
			valueA: entry2025?.hogares ?? null,
			valueB: entry2017?.hogares ?? null,
			unit: 'count'
		},
		{
			label: 'Viviendas empadronadas',
			valueA: entry2025?.viviendas_empadronadas ?? null,
			valueB: entry2017?.viviendas_empadronadas ?? null,
			unit: 'count'
		}
	]);

	let hierarchyRatioBars = $derived.by<PyramidBarItem[]>(() => {
		const rows: PyramidBarItem[] = [];
		const ratio = (num: number | null | undefined, den: number | null | undefined) =>
			num !== null && num !== undefined && den !== null && den !== undefined && den > 0
				? num / den
				: null;

		rows.push({
			label: 'Personas por hogar',
			valueA: ratio(activeEntry.pob_censada, activeEntry.hogares),
			valueB: ratio(data.profile.nationalRef?.pob_censada, data.profile.nationalRef?.hogares)
		});
		rows.push({
			label: 'Hogares / vivienda (%)',
			valueA: (() => {
				const r = ratio(activeEntry.hogares, activeEntry.viviendas_empadronadas);
				return r !== null ? r * 100 : null;
			})(),
			valueB: (() => {
				const r = ratio(
					data.profile.nationalRef?.hogares,
					data.profile.nationalRef?.viviendas_empadronadas
				);
				return r !== null ? r * 100 : null;
			})(),
			unit: 'pct'
		});
		if (data.profile.departmentalRef && data.profile.entry.geo_level !== 'departamento') {
			rows.push({
				label: `Peso vs ${data.profile.departmentalRef.nombre} (%)`,
				valueA: shareOfDept,
				valueB: null,
				unit: 'pct'
			});
		}
		return rows;
	});

	let profileProvenance = $derived<AnalysisProvenance>({
		release_id: data.releaseId,
		catalog_version: '1.0.0',
		dataset_id: selectedDataset,
		comparison_dataset_id: entry2017 && entry2025 ? 'censo_2017' : null,
		metric_id: 'conteos_oficiales_territorio',
		metric_version: 1,
		geo_level: data.profile.entry.geo_level as GeoLevel,
		territory_scope: data.profile.geoId,
		source_table: `agregados_${data.profile.entry.geo_level}`,
		n_units: 1,
		n_units_suppressed: 0,
		n_observations_valid: activeEntry.pob_censada ?? 0,
		n_excluded_or_missing: 0,
		statistical_methods: ['conteo_oficial_inei', 'comparativo_intercensal_referencial'],
		warnings: [
			activeEntry.source_mode === 'official_aggregated'
				? 'Conteos oficiales publicados INEI; las tasas por microdato requieren el paquete offline de persona/hogar/vivienda.'
				: 'Serie territorial oficial verificada.'
		],
		citation:
			data.datasets.find((d) => d.dataset_id === selectedDataset)?.citacion ??
			'INEI — Censos Nacionales del Perú',
		execution_ms: 0
	});

	// Isla interactiva de mapa cargada diferidamente solo en cliente
	type LazyGeoMap = Component<Record<string, unknown>>;
	let MapComponent = $state<LazyGeoMap | null>(null);
	$effect(() => {
		if (!browser) return;
		let alive = true;
		void import('$lib/components/map/GeoMap.svelte').then((mod) => {
			if (alive) MapComponent = mod.default as unknown as LazyGeoMap;
		});
		return () => {
			alive = false;
		};
	});

	let mapRecords = $derived.by<MapFeatureDatum[]>(() => [
		{
			geo_id: activeEntry.geo_id,
			nombre: activeEntry.nombre,
			value: activeEntry.pob_censada ?? null,
			n: activeEntry.pob_censada ?? null
		}
	]);

	let mapScale = $derived(
		buildChoroplethScale([activeEntry.pob_censada ?? 0], {
			method: 'equal_interval',
			palette: 'viridis',
			nClasses: 3
		})
	);

	let initialCamera = $derived.by(() => {
		const lon = activeEntry.lon ?? -75.25;
		const lat = activeEntry.lat ?? -9.25;
		const level = activeEntry.geo_level;
		const zoom =
			level === 'pais'
				? 4.8
				: level === 'departamento'
					? 6.4
					: level === 'provincia'
						? 7.8
						: 9.2;
		return { center: [lon, lat] as [number, number], zoom };
	});

	let exploreHref = $derived(
		resolve(
			buildModeHref('/explorar', {
				dataset: selectedDataset,
				level: (activeEntry.geo_level === 'pais' ? 'departamento' : activeEntry.geo_level) as GeoLevel,
				geo: activeEntry.geo_id,
				metric: 'agg_pob_censada'
			}) as InternalResolveTarget
		)
	);

	let compareHref = $derived(
		resolve(
			buildModeHref('/comparar', {
				dataset: 'censo_2017',
				compare: 'censo_2025',
				level: activeEntry.geo_level === 'pais' ? 'departamento' : (activeEntry.geo_level as GeoLevel),
				geo: activeEntry.geo_id,
				metric: 'agg_pob_censada'
			}) as InternalResolveTarget
		)
	);
</script>

<svelte:head>
	<title>{data.profile.entry.nombre} ({data.profile.entry.codigo}) · Ficha GeoQuipu</title>
</svelte:head>

<div class="mx-auto max-w-6xl space-y-6 px-4 py-6 sm:px-6">
	<nav aria-label="Ruta jerárquica territorial" class="flex flex-wrap items-center gap-1.5 text-xs text-slate-600">
		<a href={resolve('/')} class="font-medium text-teal-800 hover:underline">Inicio</a>
		{#each data.profile.ancestors as anc (anc.geo_id)}
			<span aria-hidden="true">/</span>
			<a
				href={resolve(buildTerritoryHref(anc.geo_id) as InternalResolveTarget)}
				class="font-medium text-teal-800 hover:underline"
			>
				{anc.nombre}
			</a>
		{/each}
		<span aria-hidden="true">/</span>
		<span class="font-semibold text-slate-900">{data.profile.entry.nombre}</span>
	</nav>

	<header class="rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs">
		<div class="flex flex-wrap items-start justify-between gap-4">
			<div class="space-y-1">
				<div class="flex flex-wrap items-center gap-2">
					<span class="rounded-full bg-teal-50 px-2.5 py-0.5 text-xs font-semibold text-teal-900">
						{formatGeoLevelLabel(data.profile.entry.geo_level)}
					</span>
					<span class="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs text-slate-700">
						UBIGEO INEI: {data.profile.entry.codigo}
					</span>
					<span class="font-mono text-xs text-slate-500">{data.profile.geoId}</span>
				</div>
				<h1 class="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
					{data.profile.entry.nombre}
				</h1>
				<p class="text-xs text-slate-600">
					{#if data.profile.entry.nombre_prov}Provincia de {data.profile.entry.nombre_prov} · {/if}
					{#if data.profile.entry.nombre_dpto}Departamento de {data.profile.entry.nombre_dpto} · {/if}
					{#if data.profile.entry.area_km2}Superficie cartográfica aprox. {formatDecimal(data.profile.entry.area_km2, 2)} km²{/if}
				</p>
			</div>

			<div class="flex flex-wrap items-center gap-2">
				<div
					role="group"
					aria-label="Seleccionar censo oficial en ficha"
					class="inline-flex rounded-lg border border-slate-300 bg-slate-50 p-0.5 text-xs"
				>
					{#if entry2017}
						<button
							type="button"
							onclick={() => (selectedDataset = 'censo_2017')}
							class="rounded-md px-2.5 py-1 font-medium transition {selectedDataset === 'censo_2017'
								? 'bg-teal-800 text-white'
								: 'text-slate-700 hover:bg-white'}"
						>
							Censo 2017
						</button>
					{/if}
					{#if entry2025}
						<button
							type="button"
							onclick={() => (selectedDataset = 'censo_2025')}
							class="rounded-md px-2.5 py-1 font-medium transition {selectedDataset === 'censo_2025'
								? 'bg-teal-800 text-white'
								: 'text-slate-700 hover:bg-white'}"
						>
							Censo 2025
						</button>
					{/if}
				</div>

				<a
					href={exploreHref}
					class="rounded-lg bg-teal-800 px-3 py-1.5 text-xs font-semibold text-white hover:bg-teal-900"
				>
					Abrir en Explorador
				</a>
				<a
					href={compareHref}
					class="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 print:hidden"
				>
					Comparar 2017 ↔ 2025
				</a>
				<button
					type="button"
					onclick={() => typeof window !== 'undefined' && window.print()}
					class="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 print:hidden"
				>
					Exportar resumen (1 pág.)
				</button>
			</div>
		</div>

		<div class="mt-4">
			<ProvenanceBadge provenance={profileProvenance} compact={true} />
		</div>
	</header>

	<section aria-label="Indicadores censales oficiales" class="grid grid-cols-1 gap-4 sm:grid-cols-3">
		<article class="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
			<p class="text-xs font-medium text-slate-500">Población censada ({selectedDataset === 'censo_2025' ? '2025' : '2017'})</p>
			<p class="mt-1 font-mono text-2xl font-bold text-slate-900">
				{activeEntry.pob_censada !== null && activeEntry.pob_censada !== undefined
					? formatIneiCount(activeEntry.pob_censada)
					: '—'}
			</p>
			<p class="mt-1 text-xs text-slate-600">
				{#if pobDeltaPct !== null}
					Variación 2017→2025: <strong class="font-mono">{pobDeltaPct >= 0 ? '+' : ''}{formatDecimal(pobDeltaPct, 2)}%</strong>
				{:else}
					Disponible únicamente en {selectedDataset === 'censo_2025' ? '2025' : '2017'}
				{/if}
			</p>
		</article>

		<article class="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
			<p class="text-xs font-medium text-slate-500">Hogares empadronados</p>
			<p class="mt-1 font-mono text-2xl font-bold text-slate-900">
				{activeEntry.hogares !== null && activeEntry.hogares !== undefined
					? formatIneiCount(activeEntry.hogares)
					: '—'}
			</p>
			<p class="mt-1 text-xs text-slate-600">
				{#if hogaresDeltaPct !== null}
					Variación 2017→2025: <strong class="font-mono">{hogaresDeltaPct >= 0 ? '+' : ''}{formatDecimal(hogaresDeltaPct, 2)}%</strong>
				{:else}
					Conteo oficial INEI
				{/if}
			</p>
		</article>

		<article class="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
			<p class="text-xs font-medium text-slate-500">Viviendas empadronadas</p>
			<p class="mt-1 font-mono text-2xl font-bold text-slate-900">
				{activeEntry.viviendas_empadronadas !== null &&
				activeEntry.viviendas_empadronadas !== undefined
					? formatIneiCount(activeEntry.viviendas_empadronadas)
					: '—'}
			</p>
			<p class="mt-1 text-xs text-slate-600">
				{#if viviendasDeltaPct !== null}
					Variación 2017→2025: <strong class="font-mono">{viviendasDeltaPct >= 0 ? '+' : ''}{formatDecimal(viviendasDeltaPct, 2)}%</strong>
				{:else if shareOfPeru !== null}
					Representa {formatDecimal(shareOfPeru, 2)}% del total nacional
				{:else}
					Conteo oficial INEI
				{/if}
			</p>
		</article>
	</section>

	<section
		aria-label="Indicadores Censales Multidimensionales"
		data-testid="territory-census-brief"
		class="rounded-2xl border border-teal-200 bg-teal-50/40 p-5 shadow-2xs"
	>
		<div class="flex flex-wrap items-center justify-between gap-2">
			<div>
				<span class="rounded-full border border-teal-300 bg-white px-2.5 py-0.5 text-[11px] font-semibold text-teal-950">
					Censo 2025 + Evolución 2017↔2025 · Diagnóstico territorial
				</span>
				<h2 class="mt-1.5 text-base font-bold text-slate-900">
					Indicadores Censales Multidimensionales ({regionalBriefQuery.data?.focus_nombre ?? data.profile.entry.nombre})
				</h2>
				<p class="text-xs text-slate-600">
					Resumen de brechas de vivienda, servicios básicos, educación y población vulnerable con comparación nacional y variación porcentual armonizada 2017↔2025.
				</p>
			</div>
			<a
				href={resolve(
					buildModeHref('/explorar', {
						dataset: 'censo_2025',
						level:
							data.profile.entry.geo_level === 'provincia'
								? 'provincia'
								: data.profile.entry.geo_level === 'distrito'
									? 'distrito'
									: 'departamento',
						metric: 'viv_agua_red_publica',
						geo: data.profile.geoId
					}) as InternalResolveTarget
				)}
				class="rounded-lg border border-teal-300 bg-white px-3 py-1.5 text-xs font-semibold text-teal-950 hover:bg-teal-100 print:hidden"
			>
				Explorar indicadores 2025
			</a>
		</div>

		{#if regionalBriefQuery.isPending}
			<p class="mt-3 text-xs text-slate-500">Calculando ficha censal multidimensional 2017↔2025…</p>
		{:else if (regionalBriefQuery.data?.census_indicators?.length ?? 0) > 0}
			<div class="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
				{#each regionalBriefQuery.data?.census_indicators ?? [] as ind (ind.metric_id)}
					<article class="rounded-xl border border-teal-200 bg-white p-3.5 shadow-2xs">
						<div class="flex items-center justify-between gap-2">
							<p class="text-xs font-semibold text-slate-700">{ind.metric_name}</p>
							<span class="rounded border border-teal-200 bg-teal-50 px-1.5 py-0.5 text-[10px] font-semibold text-teal-950">
								{ind.trust.badge_label}
							</span>
						</div>
						<p class="mt-1 font-mono text-xl font-bold text-slate-900">
							{formatMetricValue(ind.display_value, ind.unit)}
						</p>
						<p class="mt-1 text-[11px] text-slate-600 tabular-nums">
							{#if ind.ci_low !== null && ind.ci_low !== undefined && ind.ci_high !== null && ind.ci_high !== undefined}
								IC 95%: {formatMetricValue(ind.ci_low, ind.unit)} – {formatMetricValue(ind.ci_high, ind.unit)}
							{/if}
							{#if ind.national_value !== null && ind.national_value !== undefined}
								· Perú: {formatMetricValue(ind.national_value, ind.unit)}
							{/if}
							{#if ind.delta_pp_2017_2025 !== null && ind.delta_pp_2017_2025 !== undefined}
								· 2017→2025: {ind.delta_pp_2017_2025 >= 0 ? '+' : ''}{formatDecimal(ind.delta_pp_2017_2025, 1)} pp
							{/if}
						</p>
						{#if ind.plain_explanation}
							<p class="mt-1.5 text-[11px] leading-snug text-slate-600">{ind.plain_explanation}</p>
						{/if}
					</article>
				{/each}
			</div>
			{#if (regionalBriefQuery.data?.plain_caveats?.length ?? 0) > 0}
				<ul class="mt-3 space-y-1 text-[11px] text-teal-950">
					{#each regionalBriefQuery.data?.plain_caveats ?? [] as caveat (caveat)}
						<li>• {caveat}</li>
					{/each}
				</ul>
			{/if}
		{:else}
			<p class="mt-3 text-xs text-slate-600">
				Conecta con la API analítica para cargar la ficha multidimensional Censo 2025 (agua por red pública, desagüe, electricidad, educación superior, lengua indígena y brechas 2017↔2025) de este territorio.
			</p>
		{/if}
	</section>

	<div class="grid grid-cols-1 gap-5 lg:grid-cols-12">
		<div class="space-y-5 lg:col-span-7">
			<PyramidSvg
				title="Comparativo oficial intercensal INEI (2017 vs 2025)"
				subtitle="Conteos agregados oficiales en límites vigentes del operativo"
				labelA="Censo 2025"
				labelB="Censo 2017"
				rows={intercensalBars}
				mode="paired"
			/>

			<PyramidSvg
				title="Perfil territorial frente al referente nacional"
				subtitle={`Razones derivadas y participación demográfica · ${selectedDataset === 'censo_2025' ? 'Censo 2025' : 'Censo 2017'}`}
				labelA={activeEntry.nombre}
				labelB="Perú"
				rows={hierarchyRatioBars}
				mode="paired"
			/>
		</div>

		<aside class="space-y-4 lg:col-span-5">
			<section class="rounded-xl border border-slate-200 bg-white p-3 shadow-2xs">
				<div class="mb-2 flex items-center justify-between">
					<h2 class="text-sm font-semibold text-slate-900">Ubicación cartográfica oficial</h2>
					<span class="text-[11px] text-slate-500">{selectedDataset}.pmtiles</span>
				</div>
				<div class="h-72 overflow-hidden rounded-lg border border-slate-200">
					{#if MapComponent}
						<MapComponent
							pmtilesFile={`${selectedDataset}.pmtiles`}
							geoLevel={activeEntry.geo_level === 'pais' ? 'departamento' : activeEntry.geo_level}
							records={mapRecords}
							scale={mapScale}
							colorMode="choropleth"
							activeLisaFilter={null}
							unit="count"
							valueLabel="Población censada"
							selectedGeoIds={[activeEntry.geo_id]}
							hoveredGeoId={null}
							cameraView={initialCamera}
						/>
					{:else}
						<div class="flex h-full items-center justify-center bg-slate-100 text-xs text-slate-500">
							Cargando cartografía vectorial offline…
						</div>
					{/if}
				</div>
			</section>

			<section class="rounded-xl border border-slate-200 bg-white p-4 shadow-2xs">
				<h2 class="text-sm font-semibold text-slate-900">
					Unidades subordinadas ({data.profile.children.length})
				</h2>
				{#if data.profile.children.length === 0}
					<p class="mt-2 text-xs text-slate-500">
						Este territorio se encuentra en el nivel distrital mínimo disponible para navegación jerárquica.
					</p>
				{:else}
					<ul class="mt-2 grid max-h-64 grid-cols-1 gap-1.5 overflow-y-auto pr-1 sm:grid-cols-2">
						{#each data.profile.children as child (child.geo_id)}
							<li>
								<a
									href={resolve(buildTerritoryHref(child.geo_id) as InternalResolveTarget)}
									class="flex items-center justify-between rounded-md border border-slate-200 px-2.5 py-1.5 text-xs hover:border-teal-700 hover:bg-teal-50/40"
								>
									<span class="truncate font-medium text-slate-800">{child.nombre}</span>
									<span class="ml-2 shrink-0 font-mono text-[11px] text-slate-500">
										{child.pob_censada !== null && child.pob_censada !== undefined
											? formatIneiCount(child.pob_censada)
											: '—'}
									</span>
								</a>
							</li>
						{/each}
					</ul>
				{/if}
			</section>
		</aside>
	</div>
</div>
