<script lang="ts">
	import type { GeoLevel, TerritoryEntry } from '$lib/api/types';
	import {
		isSubdistritalLevel,
		normalizeHierarchyLevel,
		TERRITORY_HIERARCHY,
		type DoubleClickActionMode
	} from '$lib/territory/hierarchy';

	interface Props {
		currentLevel: GeoLevel;
		scopeGeoId: string | null;
		scopeTerritory?: TerritoryEntry | null;
		ancestors?: ReadonlyArray<TerritoryEntry>;
		dblClickMode: DoubleClickActionMode;
		compact?: boolean;
		availableSubdistrital?: boolean;
		onSelectLevel: (level: GeoLevel) => void;
		onSelectScopeGeo: (geoId: string | null, level: GeoLevel) => void;
		onChangeDblClickMode: (mode: DoubleClickActionMode) => void;
	}

	let {
		currentLevel,
		scopeGeoId,
		scopeTerritory = null,
		ancestors = [],
		dblClickMode,
		compact = false,
		availableSubdistrital = false,
		onSelectLevel,
		onSelectScopeGeo,
		onChangeDblClickMode
	}: Props = $props();

	let activeLevel = $derived(normalizeHierarchyLevel(currentLevel));
	let breadcrumbs = $derived.by(() => {
		const list: TerritoryEntry[] = [];
		for (const item of ancestors) {
			if (item.geo_id === 'pais:PER' || list.some((x) => x.geo_id === item.geo_id)) continue;
			list.push(item);
		}
		if (
			scopeTerritory &&
			scopeTerritory.geo_id !== 'pais:PER' &&
			!list.some((x) => x.geo_id === scopeTerritory.geo_id)
		) {
			list.push(scopeTerritory);
		}
		return list;
	});
</script>

<div
	aria-label="Navegación jerárquica territorial y acción de doble clic"
	class={`flex flex-col gap-2 rounded-xl border border-slate-200/90 bg-white/95 text-xs shadow-sm backdrop-blur ${
		compact ? 'px-3 py-2' : 'px-3.5 py-2.5'
	}`}
>
	<div class="flex flex-wrap items-center justify-between gap-2">
		<nav aria-label="Ruta territorial actual" class="flex flex-wrap items-center gap-1 text-[11px] text-slate-600">
			<button
				type="button"
				onclick={() => onSelectScopeGeo(null, 'departamento')}
				class={`rounded px-1.5 py-0.5 font-semibold transition ${
					!scopeGeoId || scopeGeoId === 'pais:PER'
						? 'bg-teal-900 text-white'
						: 'text-teal-900 hover:bg-teal-50'
				}`}
			>
				Perú
			</button>

			{#each breadcrumbs as crumb (crumb.geo_id)}
				{@const crumbLevel = normalizeHierarchyLevel(crumb.geo_level)}
				{@const nextForCrumb =
					crumbLevel === 'departamento'
						? ('provincia' as GeoLevel)
						: crumbLevel === 'provincia'
							? ('distrito' as GeoLevel)
							: ('distrito' as GeoLevel)}
				<span aria-hidden="true" class="text-slate-400">›</span>
				<button
					type="button"
					onclick={() => onSelectScopeGeo(crumb.geo_id, nextForCrumb)}
					class={`rounded px-1.5 py-0.5 font-medium transition ${
						scopeGeoId === crumb.geo_id
							? 'bg-teal-50 font-semibold text-teal-950 ring-1 ring-teal-700/30'
							: 'text-slate-700 hover:bg-slate-100'
					}`}
				>
					{crumb.nombre}
				</button>
			{/each}

			{#if breadcrumbs.length === 0 && scopeGeoId && scopeGeoId !== 'pais:PER'}
				<span aria-hidden="true" class="text-slate-400">›</span>
				<span class="rounded bg-teal-50 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-teal-950">
					{scopeGeoId}
				</span>
			{/if}
		</nav>

		<div class="flex items-center gap-1.5 text-[11px]">
			<span class="font-medium text-slate-500">Doble clic:</span>
			<div role="group" aria-label="Acción al hacer doble clic en el mapa" class="inline-flex rounded-md border border-slate-300 bg-slate-50 p-0.5">
				<button
					type="button"
					onclick={() => onChangeDblClickMode('drill')}
					aria-pressed={dblClickMode === 'drill'}
					class={`rounded px-2 py-0.5 font-semibold transition ${
						dblClickMode === 'drill' ? 'bg-teal-900 text-white' : 'text-slate-700 hover:bg-white'
					}`}
				>
					Profundizar nivel
				</button>
				<button
					type="button"
					onclick={() => onChangeDblClickMode('modal')}
					aria-pressed={dblClickMode === 'modal'}
					class={`rounded px-2 py-0.5 font-semibold transition ${
						dblClickMode === 'modal' ? 'bg-teal-900 text-white' : 'text-slate-700 hover:bg-white'
					}`}
				>
					Ver ficha
				</button>
			</div>
		</div>
	</div>

	<div class="flex flex-wrap items-center gap-1" role="group" aria-label="Jerarquía territorial del mapa">
		{#each TERRITORY_HIERARCHY as step, idx (step.id)}
			{@const isCurrent = activeLevel === step.id}
			{@const pendingLayer = step.subdistrital && !availableSubdistrital}
			{#if idx > 0}
				<span aria-hidden="true" class="text-[10px] text-slate-300">→</span>
			{/if}
			<button
				type="button"
				onclick={() => onSelectLevel(step.id)}
				aria-pressed={isCurrent}
				title={pendingLayer
					? `${step.label}: nivel subdistrital disponible al ingestar cartografía y microdatos subdistritales`
					: `Cargar datos al nivel ${step.label}`}
				class={`rounded-md border px-2 py-1 text-[11px] font-medium transition ${
					isCurrent
						? 'border-teal-900 bg-teal-900 text-white shadow-2xs'
						: pendingLayer
							? 'border-dashed border-slate-300 bg-slate-50 text-slate-500 hover:border-amber-400 hover:bg-amber-50 hover:text-amber-950'
							: 'border-slate-300 bg-white text-slate-700 hover:bg-slate-100'
				}`}
			>
				{compact ? step.shortLabel : step.label}
			</button>
		{/each}
	</div>

	{#if isSubdistritalLevel(activeLevel) && !availableSubdistrital}
		<div role="status" class="rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-950">
			<strong>Nivel subdistrital ({activeLevel === 'manzana' ? 'Manzanas' : 'Barrios / Urbanizaciones'}) en preparación:</strong>
			el release activo solo incluye cartografía y agregados INEI hasta nivel <strong>Distrito</strong>.
			<button
				type="button"
				onclick={() => onSelectLevel('distrito')}
				class="ml-1.5 rounded bg-amber-900 px-2 py-0.5 font-semibold text-white hover:bg-amber-950"
			>
				Volver a Distrito
			</button>
		</div>
	{/if}
</div>
