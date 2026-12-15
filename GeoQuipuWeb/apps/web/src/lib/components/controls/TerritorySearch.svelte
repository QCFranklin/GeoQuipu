<script lang="ts">
	import { resolve } from '$app/paths';
	import { createGeoQuipuClient } from '$lib/api/query-client';
	import type { TerritoryMatch } from '$lib/api/types';
	import { formatGeoLevelLabel } from '$lib/format';
	import { buildTerritoryHref, type InternalResolveTarget } from '$lib/state/url-state.svelte';

	interface Props {
		datasetId: string;
		onSelectCandidate: (candidate: TerritoryMatch) => void;
	}

	let { datasetId, onSelectCandidate }: Props = $props();

	const api = createGeoQuipuClient();
	let query = $state('');
	let loading = $state(false);
	let ambiguous = $state(false);
	let candidates = $state<TerritoryMatch[]>([]);
	let errorMsg = $state<string | null>(null);
	let timer: ReturnType<typeof setTimeout> | null = null;

	function onInputChange(nextVal: string): void {
		query = nextVal;
		errorMsg = null;
		if (timer) clearTimeout(timer);
		const trimmed = nextVal.trim();
		if (trimmed.length < 2) {
			candidates = [];
			ambiguous = false;
			return;
		}
		timer = setTimeout(() => {
			void runLookup(trimmed);
		}, 220);
	}

	async function runLookup(q: string): Promise<void> {
		loading = true;
		try {
			const res = await api.resolveTerritory({ q, dataset_id: datasetId, limit: 8 });
			candidates = res.candidates ?? [];
			ambiguous = Boolean(res.ambiguous);
		} catch (err) {
			errorMsg = err instanceof Error ? err.message : 'Error buscando territorio.';
			candidates = [];
		} finally {
			loading = false;
		}
	}
</script>

<div class="relative flex flex-col gap-1 text-xs">
	<label for="territory-search-input" class="font-semibold text-slate-700">
		Buscar territorio (nombre o UBIGEO)
	</label>
	<div class="flex items-center gap-1.5">
		<input
			id="territory-search-input"
			type="search"
			value={query}
			oninput={(e) => onInputChange((e.currentTarget as HTMLInputElement).value)}
			placeholder="Ej. Miraflores, Cusco, 150122…"
			class="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-teal-800 focus:outline-none"
		/>
		{#if loading}
			<span class="text-[11px] text-slate-500">Buscando…</span>
		{/if}
	</div>

	{#if errorMsg}
		<p class="text-[11px] text-red-700">{errorMsg}</p>
	{/if}

	{#if candidates.length > 0}
		<div
			role="region"
			aria-label="Resultados de búsqueda territorial"
			class="absolute top-full right-0 left-0 z-30 mt-1 max-h-72 overflow-y-auto rounded-lg border border-slate-300 bg-white p-1.5 shadow-xl"
		>
			{#if ambiguous}
				<p class="mb-1 rounded bg-amber-50 px-2 py-1 text-[11px] font-medium text-amber-900">
					Múltiples territorios homónimos encontrados: selecciona departamento y provincia exactos.
				</p>
			{/if}
			<ul class="space-y-1">
				{#each candidates as item (`${item.geo_id}-${item.score}`)}
					<li class="flex items-center justify-between gap-2 rounded-md p-1.5 hover:bg-slate-100">
						<button
							type="button"
							onclick={() => {
								onSelectCandidate(item);
								candidates = [];
								query = item.nombre;
							}}
							class="flex-1 text-left"
						>
							<div class="flex items-center gap-1.5">
								<span class="font-semibold text-slate-900">{item.nombre}</span>
								<span class="rounded bg-slate-100 px-1 py-0.5 font-mono text-[10px] text-slate-600">
									{item.codigo}
								</span>
							</div>
							<p class="text-[11px] text-slate-500">
								{formatGeoLevelLabel(item.geo_level)}
								{#if item.nombre_prov}· Prov. {item.nombre_prov}{/if}
								{#if item.nombre_dpto}· Dpto. {item.nombre_dpto}{/if}
							</p>
						</button>
						<a
							href={resolve(buildTerritoryHref(item.geo_id) as InternalResolveTarget)}
							class="shrink-0 rounded border border-slate-300 px-2 py-1 text-[11px] font-medium text-teal-900 hover:bg-teal-50"
						>
							Ficha
						</a>
					</li>
				{/each}
			</ul>
		</div>
	{/if}
</div>
