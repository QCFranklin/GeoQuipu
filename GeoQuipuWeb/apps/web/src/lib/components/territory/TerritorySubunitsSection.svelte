<script lang="ts">
	import type { GeoLevel, TerritoryEntry } from '$lib/api/types';
	import { formatGeoLevelLabel, formatIneiCount } from '$lib/format';

	interface SubUnitItem {
		geo_id: string;
		nombre: string;
		geo_level: string;
		pob_censada?: number | null;
	}

	interface Props {
		territory: TerritoryEntry;
		childrenCount: number;
		childrenSample: ReadonlyArray<SubUnitItem>;
		onNavigateGeo: (geoId: string) => void;
		onExploreScope?: ((geoId: string, level: GeoLevel) => void) | null;
	}

	let {
		territory,
		childrenCount,
		childrenSample,
		onNavigateGeo,
		onExploreScope = null
	}: Props = $props();

	let nextChildLevel = $derived<GeoLevel>(
		territory.geo_level === 'pais'
			? 'departamento'
			: territory.geo_level === 'departamento'
				? 'provincia'
				: territory.geo_level === 'provincia'
					? 'distrito'
					: 'centro_poblado'
	);
</script>

<div class="mt-6 border-t border-white/15 pt-4">
	{#if childrenSample.length > 0}
		<div class="flex flex-wrap items-center justify-between gap-2">
			<p class="text-[11px] font-semibold tracking-wider text-teal-200 uppercase">
				{formatGeoLevelLabel(nextChildLevel)}s en {territory.nombre} ({childrenCount})
			</p>
			{#if onExploreScope}
				<button
					type="button"
					onclick={() => onExploreScope(territory.geo_id, nextChildLevel)}
					class="rounded-md border border-white/25 bg-white/10 px-2.5 py-1 text-[11px] font-semibold text-white transition hover:bg-white/20"
				>
					Cargar {formatGeoLevelLabel(nextChildLevel).toLowerCase()}s en el mapa →
				</button>
			{/if}
		</div>

		<div class="mt-2.5 flex max-h-28 flex-wrap gap-1.5 overflow-y-auto pr-1">
			{#each childrenSample as child (child.geo_id)}
				<button
					type="button"
					onclick={() => onNavigateGeo(child.geo_id)}
					class="inline-flex items-center gap-1.5 rounded-lg border border-white/20 bg-white/10 px-2.5 py-1 text-[11px] text-white transition hover:bg-white/20"
				>
					<span class="font-medium">{child.nombre}</span>
					{#if child.pob_censada != null}
						<span class="text-teal-200/85 tabular-nums">{formatIneiCount(child.pob_censada)}</span>
					{/if}
				</button>
			{/each}
		</div>
	{:else if territory.geo_level === 'distrito'}
		<div class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/15 bg-black/20 px-3.5 py-2.5 text-[11px] text-teal-100/90">
			<div>
				<p class="font-semibold text-white">
					Subniveles territoriales: Barrios / Urbanizaciones y Manzanas
				</p>
				<p class="mt-0.5 text-teal-200/85">
					Este distrito es la unidad mínima con cartografía y agregados INEI cargados en el release actual. Las capas subdistritales se habilitarán al ingestar el paquete de centros poblados y manzanas.
				</p>
			</div>
			{#if onExploreScope && territory.parent_geo_id}
				<button
					type="button"
					onclick={() => onExploreScope(territory.parent_geo_id!, 'distrito')}
					class="shrink-0 rounded-md border border-white/25 bg-white/10 px-2.5 py-1 font-semibold text-white transition hover:bg-white/20"
				>
					Ver distritos de la provincia →
				</button>
			{/if}
		</div>
	{/if}
</div>
