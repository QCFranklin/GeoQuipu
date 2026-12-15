<script lang="ts">
	import type { GeoLevel, TerritoryEntry } from '$lib/api/types';
	import MapHierarchyBar from '$lib/components/map/MapHierarchyBar.svelte';
	import type { DoubleClickActionMode } from '$lib/territory/hierarchy';

	interface Props {
		titleLabel: string;
		currentLevel: GeoLevel;
		scopeGeoId: string | null;
		scopeTerritory: TerritoryEntry | null;
		ancestors: ReadonlyArray<TerritoryEntry>;
		dblClickMode: DoubleClickActionMode;
		onReset: () => void;
		onSelectLevel: (level: GeoLevel) => void;
		onSelectScopeGeo: (geoId: string | null, level: GeoLevel) => void;
		onChangeDblClickMode: (mode: DoubleClickActionMode) => void;
	}

	let {
		titleLabel,
		currentLevel,
		scopeGeoId,
		scopeTerritory,
		ancestors,
		dblClickMode,
		onReset,
		onSelectLevel,
		onSelectScopeGeo,
		onChangeDblClickMode
	}: Props = $props();
</script>

<div class="pointer-events-auto absolute top-2.5 left-1/2 z-20 flex w-[min(94vw,46rem)] -translate-x-1/2 flex-col gap-1.5">
	<div class="flex items-center justify-between gap-2 rounded-full border border-slate-200 bg-white/95 px-3.5 py-1 text-xs shadow-md backdrop-blur">
		<span class="truncate font-semibold text-slate-800">{titleLabel}</span>
		<button
			type="button"
			onclick={onReset}
			class="shrink-0 rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold text-[#0E4F5A] hover:bg-teal-50"
		>
			Ver todo el Perú
		</button>
	</div>

	<MapHierarchyBar
		{currentLevel}
		{scopeGeoId}
		{scopeTerritory}
		{ancestors}
		{dblClickMode}
		compact={true}
		{onSelectLevel}
		{onSelectScopeGeo}
		{onChangeDblClickMode}
	/>
</div>
