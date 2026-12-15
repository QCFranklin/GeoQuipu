<script lang="ts">
	import { resolve } from '$app/paths';
	import { createGeoQuipuClient } from '$lib/api/query-client';
	import type { GeoLevel, TerritoryProfile } from '$lib/api/types';
	import { decodeArrowIpc } from '$lib/arrow/decoder';
	import {
		formatDecimal,
		formatGeoLevelLabel,
		formatIneiCount,
		formatPercent
	} from '$lib/format';
	import {
		buildModeHref,
		buildTerritoryHref,
		type InternalResolveTarget
	} from '$lib/state/url-state.svelte';
	import TerritorySilhouetteMap from './TerritorySilhouetteMap.svelte';
	import TerritorySubunitsSection from './TerritorySubunitsSection.svelte';

	interface Props {
		geoId: string;
		initialDatasetId?: 'censo_2025' | 'censo_2017';
		focusBbox?: readonly [number, number, number, number] | null;
		onExploreScope?: ((geoId: string, level: GeoLevel) => void) | null;
		onClose: () => void;
	}

	let {
		geoId,
		initialDatasetId = 'censo_2025',
		focusBbox = null,
		onExploreScope = null,
		onClose
	}: Props = $props();

	const api = createGeoQuipuClient();

	const HERO_METRICS = [
		{ id: 'viv_agua_red_publica', label: 'AGUA POR RED PÚBLICA' },
		{ id: 'viv_electricidad_red_publica', label: 'ELECTRICIDAD POR RED' },
		{ id: 'hog_internet', label: 'HOGARES CON INTERNET' },
		{ id: 'pob_adulta_mayor', label: 'PERSONAS DE 60+' }
	] as const;

	let modalGeoId = $state('');
	let datasetOverride = $state<'censo_2025' | 'censo_2017' | null>(null);
	let activeDataset = $derived(datasetOverride ?? initialDatasetId);
	let loading = $state(true);
	let loadError = $state<string | null>(null);
	let profile = $state<TerritoryProfile | null>(null);
	let prevPop2017 = $state<number | null>(null);
	let metricValues = $state<Record<string, { value: number | null; suppressed: boolean }>>({});

	$effect(() => {
		modalGeoId = geoId;
		datasetOverride = null;
	});

	function extractBbox(p: TerritoryProfile | null): readonly [number, number, number, number] | null {
		const raw = (p?.territory as Record<string, unknown> | undefined)?.bbox;
		if (Array.isArray(raw) && raw.length === 4) {
			const nums = raw.map(Number);
			if (nums.every(Number.isFinite)) {
				return [nums[0], nums[1], nums[2], nums[3]];
			}
		}
		return focusBbox;
	}

	async function fetchMetricSingle(
		dsId: string,
		resolvedGeoId: string,
		metricId: string,
		geoLevel: GeoLevel,
		parentGeoId: string | null | undefined
	): Promise<{ value: number | null; suppressed: boolean }> {
		const safeLevel: GeoLevel =
			geoLevel === 'pais' ? 'departamento' : geoLevel;
		const buffer = await api.queryIndicatorArrow({
			dataset_id: dsId,
			metric_id: metricId,
			geo_level: safeLevel,
			parent_geo_id:
				safeLevel === 'departamento' ? null : (parentGeoId ?? null),
			methods: ['wilson_ci'],
			mode: 'auto'
		});
		const decoded = decodeArrowIpc(buffer);
		const match = decoded.rows.find((r) => String(r.geo_id ?? '') === resolvedGeoId);
		if (!match) return { value: null, suppressed: false };
		if (match.suppressed) return { value: null, suppressed: true };
		const rawVal =
			typeof match.display_value === 'number'
				? match.display_value
				: typeof match.value === 'number'
					? match.value * 100
					: null;
		return { value: rawVal, suppressed: false };
	}

	$effect(() => {
		const ds = activeDataset;
		const targetGeo = modalGeoId || geoId;
		if (!targetGeo) return;
		let cancelled = false;
		loading = true;
		loadError = null;
		metricValues = {};
		prevPop2017 = null;

		void (async () => {
			try {
				const prof = await api.getTerritoryProfile(targetGeo, ds);
				if (cancelled) return;
				profile = prof;

				const resolvedGeo = prof.territory.geo_id;
				const level = prof.territory.geo_level as GeoLevel;
				const parentId = prof.territory.parent_geo_id ?? null;

				const metricPromises = HERO_METRICS.map(async (m) => {
					try {
						const val = await fetchMetricSingle(ds, resolvedGeo, m.id, level, parentId);
						return [m.id, val] as const;
					} catch {
						return [m.id, { value: null, suppressed: false }] as const;
					}
				});

				const prevPromise =
					ds === 'censo_2025'
						? api
								.getTerritoryProfile(resolvedGeo, 'censo_2017')
								.then((p) => p.official_counts.pob_censada ?? null)
								.catch(() => null)
						: Promise.resolve(null);

				const [metricEntries, prevPop] = await Promise.all([
					Promise.all(metricPromises),
					prevPromise
				]);
				if (cancelled) return;

				const nextMap: Record<string, { value: number | null; suppressed: boolean }> = {};
				for (const [id, val] of metricEntries) {
					nextMap[id] = val;
				}
				metricValues = nextMap;
				prevPop2017 = prevPop;
			} catch (err) {
				if (!cancelled) {
					loadError =
						err instanceof Error
							? err.message
							: 'No se pudo cargar la ficha del territorio.';
				}
			} finally {
				if (!cancelled) loading = false;
			}
		})();

		return () => {
			cancelled = true;
		};
	});

	function handleWindowKeydown(event: KeyboardEvent): void {
		if (event.key === 'Escape') {
			event.stopPropagation();
			onClose();
		}
	}

	let territory = $derived(profile?.territory ?? null);
	let effectiveGeoId = $derived(territory?.geo_id ?? (modalGeoId || geoId));
	let counts = $derived(profile?.official_counts ?? null);
	let personsPerHome = $derived.by(() => {
		if (
			counts?.pob_censada &&
			counts?.hogares &&
			counts.hogares > 0
		) {
			return counts.pob_censada / counts.hogares;
		}
		return null;
	});
	let popDeltaPct = $derived.by(() => {
		if (
			activeDataset === 'censo_2025' &&
			counts?.pob_censada &&
			prevPop2017 &&
			prevPop2017 > 0
		) {
			return ((counts.pob_censada - prevPop2017) / prevPop2017) * 100;
		}
		return null;
	});
	let heroHeading = $derived.by(() => {
		if (!territory) return 'Cargando territorio…';
		const lvl = territory.geo_level;
		if (lvl === 'departamento') return `Departamento de ${territory.nombre}`;
		if (lvl === 'provincia') return `Provincia de ${territory.nombre}`;
		if (lvl === 'distrito') return `Distrito de ${territory.nombre}`;
		return territory.nombre;
	});
	let compareHref = $derived(
		resolve(
			buildModeHref('/comparar', {
				dataset: 'censo_2017',
				compare: 'censo_2025',
				level:
					territory?.geo_level === 'pais'
						? 'departamento'
						: ((territory?.geo_level as GeoLevel) ?? 'distrito'),
				geo: effectiveGeoId,
				metric: 'viv_electricidad_red_publica'
			}) as InternalResolveTarget
		)
	);
	let fullProfileHref = $derived(
		resolve(buildTerritoryHref(effectiveGeoId) as InternalResolveTarget)
	);
</script>

<svelte:window onkeydown={handleWindowKeydown} />

<div
	role="dialog"
	aria-modal="true"
	aria-label={heroHeading}
	tabindex="-1"
	class="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-6"
>
	<button
		type="button"
		aria-label="Cerrar ficha del territorio"
		onclick={onClose}
		class="fixed inset-0 bg-slate-950/70 backdrop-blur-sm"
	></button>
	<div
		class="relative z-10 max-h-[92vh] w-full max-w-5xl overflow-y-auto rounded-3xl border border-teal-700/40 bg-gradient-to-br from-[#082f3a] via-[#0d414e] to-[#135563] p-6 text-white shadow-2xl sm:p-8"
	>
		<!-- Barra superior -->
		<div class="flex flex-wrap items-center justify-between gap-3">
			<div class="flex flex-wrap items-center gap-2">
				<a
					href={compareHref}
					class="inline-flex items-center gap-1.5 rounded-lg border border-white/25 bg-white/10 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-white/20"
				>
					<span aria-hidden="true">⇄</span>
					<span>Comparar este territorio</span>
				</a>

				<div
					role="group"
					aria-label="Seleccionar operativo censal"
					class="inline-flex rounded-lg border border-white/20 bg-black/20 p-0.5 text-xs"
				>
					<button
						type="button"
						onclick={() => (datasetOverride = 'censo_2025')}
						class={`rounded-md px-2.5 py-1 font-semibold transition ${
							activeDataset === 'censo_2025'
								? 'bg-white text-[#082f3a]'
								: 'text-white/80 hover:text-white'
						}`}
					>
						Censo 2025
					</button>
					<button
						type="button"
						onclick={() => (datasetOverride = 'censo_2017')}
						class={`rounded-md px-2.5 py-1 font-semibold transition ${
							activeDataset === 'censo_2017'
								? 'bg-white text-[#082f3a]'
								: 'text-white/80 hover:text-white'
						}`}
					>
						Censo 2017
					</button>
				</div>
			</div>

			<div class="flex items-center gap-2">
				<a
					href={fullProfileHref}
					class="rounded-lg border border-white/25 bg-white/10 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-white/20"
				>
					Ficha completa
				</a>
				<button
					type="button"
					onclick={onClose}
					aria-label="Cerrar resumen del territorio"
					class="rounded-lg border border-white/25 bg-white/10 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-white/20"
				>
					✕ Cerrar
				</button>
			</div>
		</div>

		{#if loadError}
			<div class="mt-6 rounded-xl border border-rose-300/40 bg-rose-950/60 p-4 text-sm text-rose-100">
				{loadError}
			</div>
		{:else}
			<!-- Hero superior: breadcrumb + título + mapa silueta -->
			<div class="mt-6 grid items-center gap-6 lg:grid-cols-12">
				<div class="space-y-2 lg:col-span-7">
					<nav aria-label="Jerarquía territorial" class="flex flex-wrap items-center gap-1.5 text-[11px] tracking-wider text-teal-200/85 uppercase">
						<button
							type="button"
							onclick={() => (modalGeoId = 'pais:PER')}
							class="rounded px-1 py-0.5 hover:bg-white/10 hover:text-white"
						>
							Perú
						</button>
						{#each (profile?.ancestors ?? []).filter((a) => a.geo_id !== 'pais:PER') as anc (anc.geo_id)}
							<span aria-hidden="true">/</span>
							<button
								type="button"
								onclick={() => (modalGeoId = anc.geo_id)}
								class="rounded px-1 py-0.5 hover:bg-white/10 hover:text-white"
							>
								{formatGeoLevelLabel(anc.geo_level)} {anc.nombre}
							</button>
						{/each}
						{#if territory && territory.geo_id !== 'pais:PER'}
							<span aria-hidden="true">/</span>
							<span class="font-semibold text-white">
								{formatGeoLevelLabel(territory.geo_level)} {territory.nombre}
							</span>
						{/if}
					</nav>

					<h2 class="text-3xl font-bold tracking-tight text-white sm:text-5xl">
						{heroHeading}
					</h2>

					<div class="flex flex-wrap items-center gap-3 pt-1 text-xs text-teal-100/85">
						{#if territory?.codigo}
							<span class="rounded bg-white/10 px-2 py-0.5 font-mono text-[11px]">
								UBIGEO {territory.codigo}
							</span>
						{/if}
						{#if territory?.area_km2}
							<span>Superficie aprox. {formatDecimal(territory.area_km2, 1)} km²</span>
						{/if}
						{#if profile && profile.children_count > 0}
							<span>{profile.children_count} subunidades</span>
						{/if}
					</div>
				</div>

				<div class="lg:col-span-5">
					{#if territory}
						<TerritorySilhouetteMap
							datasetId={activeDataset}
							geoId={effectiveGeoId}
							geoLevel={territory.geo_level}
							territoryName={territory.nombre}
							subtitleLabel={territory.nombre_dpto
								? `${territory.nombre_dpto} · Perú`
								: 'Perú · INEI'}
							bbox={extractBbox(profile)}
							lon={territory.lon ?? null}
							lat={territory.lat ?? null}
							subItems={profile?.children_sample ?? []}
						/>
					{/if}
				</div>
			</div>

			<!-- Grilla 2x4 KPI estilo CensoLab -->
			<div class="mt-8 grid grid-cols-2 gap-4 border-t border-white/15 pt-6 sm:grid-cols-4 sm:gap-6">
				<div class="text-center">
					<p class="text-[11px] font-medium tracking-widest text-teal-200/85 uppercase">
						Habitantes
					</p>
					<p class="mt-1.5 text-2xl font-bold text-white tabular-nums sm:text-3xl">
						{loading && !counts
							? '…'
							: counts?.pob_censada != null
								? formatIneiCount(counts.pob_censada)
								: 'N/D'}
					</p>
					{#if popDeltaPct !== null}
						<p class="mt-0.5 text-[11px] text-teal-200">
							{popDeltaPct >= 0 ? '+' : ''}{formatDecimal(popDeltaPct, 1)}% vs 2017
						</p>
					{/if}
				</div>

				<div class="text-center">
					<p class="text-[11px] font-medium tracking-widest text-teal-200/85 uppercase">
						Hogares
					</p>
					<p class="mt-1.5 text-2xl font-bold text-white tabular-nums sm:text-3xl">
						{loading && !counts
							? '…'
							: counts?.hogares != null
								? formatIneiCount(counts.hogares)
								: 'N/D'}
					</p>
				</div>

				<div class="text-center">
					<p class="text-[11px] font-medium tracking-widest text-teal-200/85 uppercase">
						Viviendas
					</p>
					<p class="mt-1.5 text-2xl font-bold text-white tabular-nums sm:text-3xl">
						{loading && !counts
							? '…'
							: counts?.viviendas_empadronadas != null
								? formatIneiCount(counts.viviendas_empadronadas)
								: 'N/D'}
					</p>
				</div>

				<div class="text-center">
					<p class="text-[11px] font-medium tracking-widest text-teal-200/85 uppercase">
						Personas por hogar
					</p>
					<p class="mt-1.5 text-2xl font-bold text-white tabular-nums sm:text-3xl">
						{loading && !counts
							? '…'
							: personsPerHome != null
								? formatDecimal(personsPerHome, 1)
								: 'N/D'}
					</p>
				</div>

				{#each HERO_METRICS as m (m.id)}
					{@const val = metricValues[m.id]}
					<div class="text-center">
						<p class="text-[11px] font-medium tracking-widest text-teal-200/85 uppercase">
							{m.label}
						</p>
						<p class="mt-1.5 text-2xl font-bold text-white tabular-nums sm:text-3xl">
							{#if loading && !val}
								…
							{:else if val?.suppressed}
								Suprimido
							{:else if val?.value != null}
								{formatPercent(val.value)}
							{:else}
								N/D
							{/if}
						</p>
					</div>
				{/each}
			</div>

			{#if territory}
				<TerritorySubunitsSection
					{territory}
					childrenCount={profile?.children_count ?? 0}
					childrenSample={profile?.children_sample ?? []}
					onNavigateGeo={(nextGeo) => (modalGeoId = nextGeo)}
					onExploreScope={onExploreScope
						? (nextGeo, nextLvl) => {
								onExploreScope(nextGeo, nextLvl);
								onClose();
							}
						: null}
				/>
			{/if}

			<p class="mt-5 text-center text-[11px] text-teal-200/75">
				Fuente oficial: INEI — {activeDataset === 'censo_2025' ? 'Censo 2025' : 'Censo 2017'} · Códigos UBIGEO tratados como texto.
			</p>
		{/if}
	</div>
</div>
