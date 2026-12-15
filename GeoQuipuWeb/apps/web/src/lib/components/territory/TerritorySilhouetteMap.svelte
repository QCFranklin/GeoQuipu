<script lang="ts">
	import maplibregl from 'maplibre-gl';
	import { onDestroy, onMount } from 'svelte';
	import { formatGeoLevelLabel, formatIneiCount } from '$lib/format';
	import { buildPmtilesSourceUrl, ensurePmtilesProtocol } from '../map/pmtiles-protocol';

	interface SubTerritoryItem {
		geo_id: string;
		nombre: string;
		pob_censada?: number | null;
	}

	interface Props {
		datasetId: 'censo_2025' | 'censo_2017';
		geoId: string;
		geoLevel: string;
		territoryName: string;
		subtitleLabel?: string;
		bbox?: ReadonlyArray<number> | null;
		lon?: number | null;
		lat?: number | null;
		subItems?: ReadonlyArray<SubTerritoryItem>;
	}

	let {
		datasetId,
		geoId,
		geoLevel,
		territoryName,
		subtitleLabel = 'Perú · INEI',
		bbox = null,
		lon = null,
		lat = null,
		subItems = []
	}: Props = $props();

	let containerEl = $state<HTMLDivElement | null>(null);
	let styleMode = $state<'transparent' | 'filled'>('transparent');
	let subLayerMode = $state<'distrito' | 'provincia'>('distrito');
	let hoverInfo = $state<{ nombre: string; pob: number | null; x: number; y: number } | null>(null);

	let mapInstance: maplibregl.Map | null = null;
	let loadedKey = '';

	let canToggleSubLayers = $derived(geoLevel === 'departamento');
	let activeSourceLayer = $derived.by((): 'departamento' | 'provincia' | 'distrito' => {
		if (geoLevel === 'pais') return 'departamento';
		if (geoLevel === 'departamento') return subLayerMode;
		if (geoLevel === 'provincia') return 'distrito';
		return 'distrito';
	});

	let activePrefix = $derived.by((): string | null => {
		const [, code] = geoId.split(':');
		if (!code) return null;
		if (geoLevel === 'departamento') {
			return subLayerMode === 'provincia' ? `prov:${code}` : `dist:${code}`;
		}
		if (geoLevel === 'provincia') {
			return `dist:${code}`;
		}
		return null;
	});

	let subCountMap = $derived.by(() => {
		const map: Record<string, SubTerritoryItem> = {};
		for (const item of subItems) {
			map[item.geo_id] = item;
		}
		return map;
	});

	function buildSilhouetteStyle(): maplibregl.StyleSpecification {
		const fillAlpha = styleMode === 'filled' ? 0.34 : 0.1;
		return {
			version: 8,
			name: `GeoQuipu Silhouette · ${datasetId}`,
			sources: {
				'inei-silhouette': {
					type: 'vector',
					url: buildPmtilesSourceUrl(`${datasetId}.pmtiles`),
					promoteId: 'geo_id'
				}
			},
			layers: [
				{
					id: 'sil-fill',
					type: 'fill',
					source: 'inei-silhouette',
					'source-layer': activeSourceLayer,
					paint: {
						'fill-color': [
							'case',
							['boolean', ['feature-state', 'hovered'], false],
							'#5eead4',
							'#ffffff'
						],
						'fill-opacity': [
							'case',
							['boolean', ['feature-state', 'hovered'], false],
							0.38,
							fillAlpha
						]
					}
				},
				{
					id: 'sil-line',
					type: 'line',
					source: 'inei-silhouette',
					'source-layer': activeSourceLayer,
					paint: {
						'line-color': '#ffffff',
						'line-width': [
							'case',
							['boolean', ['feature-state', 'hovered'], false],
							2.0,
							geoLevel === 'distrito' ? 1.8 : 1.15
						],
						'line-opacity': 0.9
					}
				}
			]
		};
	}

	function applyFilterAndCamera(map: maplibregl.Map): void {
		let filterExpr: maplibregl.FilterSpecification | null = null;
		if (geoLevel === 'distrito') {
			filterExpr = ['==', ['get', 'geo_id'], geoId];
		} else if (activePrefix) {
			filterExpr = ['==', ['slice', ['get', 'geo_id'], 0, activePrefix.length], activePrefix];
		} else if (geoLevel !== 'pais') {
			filterExpr = ['==', ['get', 'geo_id'], geoId];
		}

		for (const lid of ['sil-fill', 'sil-line']) {
			if (map.getLayer(lid)) {
				map.setFilter(lid, filterExpr);
			}
		}

		const floorZoom = activeSourceLayer === 'distrito' ? 5.0 : 4.0;
		map.setMinZoom(floorZoom);

		if (bbox && bbox.length === 4 && bbox.every(Number.isFinite)) {
			map.fitBounds(
				[
					[bbox[0], bbox[1]],
					[bbox[2], bbox[3]]
				],
				{ padding: 20, maxZoom: geoLevel === 'distrito' ? 13.0 : 12.2, duration: 0 }
			);
			if (activeSourceLayer === 'distrito' && map.getZoom() < 5.0) {
				map.setZoom(5.05);
			}
		} else if (lon !== null && lat !== null) {
			map.jumpTo({ center: [lon, lat], zoom: activeSourceLayer === 'distrito' ? 7.5 : 6.2 });
		}
	}

	onMount(() => {
		if (!containerEl) return;
		ensurePmtilesProtocol();
		loadedKey = `${datasetId}::${activeSourceLayer}::${styleMode}::${geoId}`;

		const map = new maplibregl.Map({
			container: containerEl,
			style: buildSilhouetteStyle(),
			center: lon !== null && lat !== null ? [lon, lat] : [-75.25, -9.25],
			zoom: activeSourceLayer === 'distrito' ? 6.0 : 5.0,
			minZoom: activeSourceLayer === 'distrito' ? 5.0 : 4.0,
			maxZoom: 13.0,
			attributionControl: false,
			interactive: true,
			canvasContextAttributes: { alpha: true }
		});

		let hoveredId: string | null = null;
		map.on('mousemove', 'sil-fill', (e) => {
			const feat = e.features?.[0];
			if (!feat) return;
			const gid = String(feat.properties?.geo_id ?? feat.id ?? '');
			if (!gid) return;
			if (hoveredId && hoveredId !== gid) {
				try {
					map.setFeatureState(
						{ source: 'inei-silhouette', sourceLayer: activeSourceLayer, id: hoveredId },
						{ hovered: false }
					);
				} catch {
					// noop
				}
			}
			hoveredId = gid;
			try {
				map.setFeatureState(
					{ source: 'inei-silhouette', sourceLayer: activeSourceLayer, id: gid },
					{ hovered: true }
				);
			} catch {
				// noop
			}
			map.getCanvas().style.cursor = 'pointer';
			const item = subCountMap[gid];
			hoverInfo = {
				nombre: item?.nombre ?? String(feat.properties?.nombre ?? territoryName),
				pob: item?.pob_censada ?? null,
				x: e.point.x,
				y: e.point.y
			};
		});

		map.on('mouseleave', 'sil-fill', () => {
			if (hoveredId) {
				try {
					map.setFeatureState(
						{ source: 'inei-silhouette', sourceLayer: activeSourceLayer, id: hoveredId },
						{ hovered: false }
					);
				} catch {
					// noop
				}
			}
			hoveredId = null;
			map.getCanvas().style.cursor = '';
			hoverInfo = null;
		});

		map.on('load', () => {
			applyFilterAndCamera(map);
		});
		map.on('style.load', () => {
			applyFilterAndCamera(map);
		});

		mapInstance = map;
	});

	$effect(() => {
		const map = mapInstance;
		const nextKey = `${datasetId}::${activeSourceLayer}::${styleMode}::${geoId}`;
		if (!map || nextKey === loadedKey) return;
		loadedKey = nextKey;
		map.setStyle(buildSilhouetteStyle());
	});

	onDestroy(() => {
		mapInstance?.remove();
		mapInstance = null;
	});
</script>

<div class="relative flex flex-col items-end gap-2">
	<div class="flex flex-wrap items-center justify-end gap-1.5">
		<div class="inline-flex rounded-lg border border-white/25 bg-white/10 p-0.5 text-[11px] backdrop-blur">
			<button
				type="button"
				onclick={() => (styleMode = 'transparent')}
				class={`rounded-md px-2.5 py-1 font-medium transition ${
					styleMode === 'transparent' ? 'bg-white text-[#0b3945]' : 'text-white/85 hover:text-white'
				}`}
			>
				Transparente
			</button>
			<button
				type="button"
				onclick={() => (styleMode = 'filled')}
				class={`rounded-md px-2.5 py-1 font-medium transition ${
					styleMode === 'filled' ? 'bg-white text-[#0b3945]' : 'text-white/85 hover:text-white'
				}`}
			>
				Relleno
			</button>
		</div>

		{#if canToggleSubLayers}
			<div class="inline-flex rounded-lg border border-white/25 bg-white/10 p-0.5 text-[11px] backdrop-blur">
				<button
					type="button"
					onclick={() => (subLayerMode = 'distrito')}
					class={`rounded-md px-2.5 py-1 font-medium transition ${
						subLayerMode === 'distrito' ? 'bg-white text-[#0b3945]' : 'text-white/85 hover:text-white'
					}`}
				>
					Distritos
				</button>
				<button
					type="button"
					onclick={() => (subLayerMode = 'provincia')}
					class={`rounded-md px-2.5 py-1 font-medium transition ${
						subLayerMode === 'provincia' ? 'bg-white text-[#0b3945]' : 'text-white/85 hover:text-white'
					}`}
				>
					Provincias
				</button>
			</div>
		{/if}
	</div>

	<div class="relative h-56 w-full min-w-[260px] sm:h-64 sm:w-96">
		<div
			bind:this={containerEl}
			aria-label={`Contorno cartográfico de ${territoryName}`}
			class="h-full w-full"
		></div>

		{#if hoverInfo}
			<div
				role="tooltip"
				class="pointer-events-none absolute z-20 max-w-[220px] rounded-lg border border-white/25 bg-[#082d37]/95 px-2.5 py-1.5 text-[11px] text-white shadow-lg"
				style={`left: ${Math.min(Math.max(hoverInfo.x + 10, 8), 210)}px; top: ${Math.min(Math.max(hoverInfo.y - 12, 8), 180)}px;`}
			>
				<p class="font-bold">{hoverInfo.nombre}</p>
				{#if hoverInfo.pob !== null}
					<p class="text-teal-200 tabular-nums">{formatIneiCount(hoverInfo.pob)} hab.</p>
				{/if}
			</div>
		{:else}
			<div
				class="pointer-events-none absolute right-2 bottom-2 rounded-lg border border-white/20 bg-[#082d37]/75 px-2.5 py-1.5 text-right text-[10px] text-white/90 backdrop-blur"
			>
				<p class="font-semibold">
					{geoLevel === 'distrito'
						? `${formatGeoLevelLabel(geoLevel)} de ${territoryName}`
						: `${subLayerMode === 'provincia' && geoLevel === 'departamento' ? 'Provincias' : 'Distritos'} de ${territoryName}`}
				</p>
				<p class="text-teal-200/85">{subtitleLabel}</p>
			</div>
		{/if}
	</div>
</div>
