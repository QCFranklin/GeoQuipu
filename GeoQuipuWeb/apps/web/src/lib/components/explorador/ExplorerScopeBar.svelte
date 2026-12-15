<script lang="ts">
	import type { GeoLevel } from '$lib/api/types';

	interface Props {
		geoLevel: GeoLevel;
		nationalBannerValue: string | null;
		scopeGeoId: string | null;
		scopeLabel: string | null;
		isolateScopeOnMap: boolean;
		selectedGeoIds: ReadonlyArray<string>;
		onToggleIsolate: () => void;
		onOpenHero: (geoId: string) => void;
		onClearScope: () => void;
		onClearSelection: () => void;
	}

	let {
		geoLevel,
		nationalBannerValue,
		scopeGeoId,
		scopeLabel,
		isolateScopeOnMap,
		selectedGeoIds,
		onToggleIsolate,
		onOpenHero,
		onClearScope,
		onClearSelection
	}: Props = $props();
</script>

{#if scopeGeoId || selectedGeoIds.length > 0 || geoLevel === 'pais'}
	<div class="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-2.5 text-xs">
		{#if geoLevel === 'pais'}
			<span class="rounded-full bg-teal-900 px-2.5 py-0.5 font-semibold text-white">
				Perú (Nacional){nationalBannerValue ? `: ${nationalBannerValue}` : ''} · Vista departamental en mapa
			</span>
		{/if}
		{#if scopeGeoId && scopeGeoId !== 'pais:PER'}
			<span class="rounded-full bg-teal-900/10 px-2.5 py-0.5 font-medium text-teal-950">
				Ámbito: {scopeLabel}
			</span>
			<button
				type="button"
				onclick={onToggleIsolate}
				class="rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
			>
				{isolateScopeOnMap ? 'Mostrar todo el Perú en mapa' : 'Aislar ámbito en mapa'}
			</button>
			<button
				type="button"
				onclick={() => onOpenHero(scopeGeoId)}
				class="rounded border border-teal-800/30 bg-teal-50 px-2 py-0.5 text-[11px] font-semibold text-teal-900 hover:bg-teal-100"
			>
				Ver ficha del ámbito
			</button>
			<button
				type="button"
				onclick={onClearScope}
				class="rounded border border-slate-300 px-2 py-0.5 text-[11px] hover:bg-slate-100"
			>
				Quitar filtro ámbito
			</button>
		{/if}
		{#if selectedGeoIds.length > 0}
			<span class="rounded-full bg-amber-100 px-2.5 py-0.5 font-medium text-amber-950">
				{selectedGeoIds.length} seleccionados (brushing activo)
			</span>
			{#if selectedGeoIds.length === 1}
				<button
					type="button"
					onclick={() => onOpenHero(selectedGeoIds[0])}
					class="rounded border border-teal-800/30 bg-teal-50 px-2 py-0.5 text-[11px] font-semibold text-teal-900 hover:bg-teal-100"
				>
					Abrir ficha seleccionada
				</button>
			{/if}
			<button
				type="button"
				onclick={onClearSelection}
				class="rounded border border-slate-300 px-2 py-0.5 text-[11px] hover:bg-slate-100"
			>
				Limpiar selección
			</button>
		{/if}
	</div>
{/if}
