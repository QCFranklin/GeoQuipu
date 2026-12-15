<script lang="ts">
	import 'maplibre-gl/dist/maplibre-gl.css';
	import { MapLibreOverlay } from '@deck.gl/maplibre';
	import type * as arrow from 'apache-arrow';
	import maplibregl from 'maplibre-gl';
	import { onDestroy, onMount } from 'svelte';
	import { SvelteMap } from 'svelte/reactivity';
	import type { GeoLevel } from '$lib/api/types';
	import type { ChoroplethScale, LisaClusterCode } from '$lib/color/scales';
	import { buildGeoArrowOverlayLayers, type GeoArrowOverlayKind } from './layers/geoarrow-overlay';
	import {
		computeProjectedLabels,
		type MapCameraView,
		type MapFeatureDatum,
		type MapTooltipInfo,
		type ProjectedMapLabel
	} from './map-labels';
	import {
		applyMapScopeFilter,
		bindVectorMapInteractions,
		minZoomForSource,
		PERU_CENTER,
		PERU_DEFAULT_ZOOM,
		syncMapFeatureStates,
		zoomToRenderedGeoId
	} from './maplibre-bridge';
	import MapLabelsOverlay from './MapLabelsOverlay.svelte';
	import MapSkeleton from './MapSkeleton.svelte';
	import MapTooltip from './MapTooltip.svelte';
	import {
		buildVectorChoroplethStyle,
		ensurePmtilesProtocol,
		resolveSourceLayerForLevel
	} from './pmtiles-protocol';

	interface Props {
		pmtilesFile: string;
		geoLevel: GeoLevel;
		records: ReadonlyArray<MapFeatureDatum>;
		scale?: ChoroplethScale | null;
		colorMode?: 'choropleth' | 'lisa';
		activeLisaFilter?: LisaClusterCode | null;
		unit?: string;
		valueLabel?: string;
		selectedGeoIds?: ReadonlyArray<string>;
		hoveredGeoId?: string | null;
		focusGeoId?: string | null;
		isolatedGeoIds?: ReadonlyArray<string> | null;
		isolatedPrefix?: string | null;
		focusBbox?: readonly [number, number, number, number] | null;
		cleanStyle?: boolean;
		showLabels?: boolean;
		geoArrowTable?: arrow.Table | null;
		geoArrowKind?: GeoArrowOverlayKind;
		cameraView?: MapCameraView | null;
		heightClass?: string;
		ariaLabel?: string;
		doubleClickHint?: string;
		onSelectGeo?: (geoId: string, multi: boolean) => void;
		onDoubleClickGeo?: (geoId: string) => void;
		onHoverGeo?: (geoId: string | null) => void;
		onCameraChange?: (view: MapCameraView) => void;
	}

	let {
		pmtilesFile,
		geoLevel,
		records,
		scale = null,
		colorMode = 'choropleth',
		activeLisaFilter = null,
		unit = 'percent',
		valueLabel = 'Valor',
		selectedGeoIds = [],
		hoveredGeoId = null,
		focusGeoId = null,
		isolatedGeoIds = null,
		isolatedPrefix = null,
		focusBbox = null,
		cleanStyle = false,
		showLabels = false,
		geoArrowTable = null,
		geoArrowKind = 'point',
		cameraView = null,
		heightClass = 'h-[480px] lg:h-[600px]',
		ariaLabel = 'Mapa coroplético interactivo del Perú',
		doubleClickHint = 'Doble clic para ver ficha del territorio',
		onSelectGeo,
		onDoubleClickGeo,
		onHoverGeo,
		onCameraChange
	}: Props = $props();

	let mapContainer = $state<HTMLDivElement | null>(null);
	let mapReady = $state(false);
	let mapError = $state<string | null>(null);
	let projectedLabels = $state<ProjectedMapLabel[]>([]);
	let tooltipInfo = $state<MapTooltipInfo | null>(null);

	let mapInstance: maplibregl.Map | null = null;
	let deckOverlay: MapLibreOverlay | null = null;
	let loadedStyleKey = '';
	let appliedFilterKey = '__unset__';
	let appliedStateKeys: Array<{ sourceLayer: string; id: string }> = [];
	let currentHoveredFeatureId: string | null = null;
	let isApplyingExternalCamera = false;
	const renderedCentersCache: Record<string, [number, number]> = {};

	let activeSourceLayer = $derived(resolveSourceLayerForLevel(pmtilesFile, geoLevel));
	let recordMap = $derived.by(() => {
		const m = new SvelteMap<string, MapFeatureDatum>();
		for (const row of records) m.set(row.geo_id, row);
		return m;
	});

	function updateLabels(): void {
		if (!showLabels || !mapInstance || !mapReady || !mapContainer) {
			projectedLabels = [];
			return;
		}
		projectedLabels = computeProjectedLabels({
			map: mapInstance,
			container: mapContainer,
			records,
			selectedGeoIds,
			focusGeoId,
			isolatedGeoIds,
			isolatedPrefix,
			focusBbox,
			cleanStyle,
			unit,
			renderedCentersCache
		});
	}

	function syncFeatureStates(): void {
		appliedStateKeys = syncMapFeatureStates({
			map: mapInstance,
			records,
			recordMap,
			activeSourceLayer,
			selectedGeoIds,
			hoveredGeoId,
			currentHoveredFeatureId,
			appliedStateKeys,
			cleanStyle,
			colorMode,
			activeLisaFilter,
			scale
		});
	}

	function applyScopeFilter(map: maplibregl.Map): void {
		appliedFilterKey = applyMapScopeFilter(map, isolatedGeoIds, isolatedPrefix, appliedFilterKey);
	}

	function resetPeruView(): void {
		const targetZoom = Math.max(PERU_DEFAULT_ZOOM, minZoomForSource(pmtilesFile, activeSourceLayer));
		mapInstance?.flyTo({ center: PERU_CENTER, zoom: targetZoom, bearing: 0, pitch: 0, duration: 450 });
	}

	onMount(() => {
		if (!mapContainer) return;
		ensurePmtilesProtocol();

		loadedStyleKey = `${pmtilesFile}::${activeSourceLayer}::${cleanStyle ? 'clean' : 'tech'}`;
		const initialMinZoom = minZoomForSource(pmtilesFile, activeSourceLayer);

		try {
			const map = new maplibregl.Map({
				container: mapContainer,
				style: buildVectorChoroplethStyle(pmtilesFile, activeSourceLayer, { cleanStyle }),
				center: cameraView?.center ?? PERU_CENTER,
				zoom: Math.max(cameraView?.zoom ?? PERU_DEFAULT_ZOOM, initialMinZoom),
				minZoom: initialMinZoom,
				maxZoom: 13.5,
				attributionControl: false
			});

			if (onDoubleClickGeo) map.doubleClickZoom.disable();
			map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
			map.addControl(new maplibregl.ScaleControl({ unit: 'metric' }), 'bottom-left');

			deckOverlay = new MapLibreOverlay({ interleaved: true, layers: [] });
			map.addControl(deckOverlay as unknown as maplibregl.IControl);

			map.on('load', () => {
				mapReady = true;
				applyScopeFilter(map);
				syncFeatureStates();
				if (focusBbox) {
					map.fitBounds([[focusBbox[0], focusBbox[1]], [focusBbox[2], focusBbox[3]]], {
						padding: 64,
						maxZoom: 12.5,
						duration: 550
					});
				}
				updateLabels();
			});

			map.on('style.load', () => {
				appliedFilterKey = '__unset__';
				for (const key of Object.keys(renderedCentersCache)) delete renderedCentersCache[key];
				const floorZoom = minZoomForSource(pmtilesFile, activeSourceLayer);
				map.setMinZoom(floorZoom);
				if (map.getZoom() < floorZoom && !focusBbox) map.setZoom(floorZoom + 0.05);
				applyScopeFilter(map);
				syncFeatureStates();
				updateLabels();
			});

			map.on('idle', () => {
				applyScopeFilter(map);
				syncFeatureStates();
				if (showLabels) updateLabels();
			});

			map.on('resize', () => {
				if (showLabels) updateLabels();
			});

			map.on('move', () => {
				if (showLabels) updateLabels();
				if (isApplyingExternalCamera || !onCameraChange) return;
				const center = map.getCenter();
				onCameraChange({
					center: [center.lng, center.lat],
					zoom: map.getZoom(),
					bearing: map.getBearing(),
					pitch: map.getPitch()
				});
			});

			map.on('error', (ev) => {
				const msg = ev?.error?.message ?? '';
				if (msg && !msg.includes('AbortError')) mapError = msg;
			});

			bindVectorMapInteractions(map, {
				getSourceLayer: () => activeSourceLayer,
				getDatum: (gid) => recordMap.get(gid) ?? null,
				getCurrentHoverId: () => currentHoveredFeatureId,
				setCurrentHoverId: (gid) => {
					currentHoveredFeatureId = gid;
				},
				setTooltip: (info) => {
					tooltipInfo = info;
				},
				onHoverGeo,
				onSelectGeo,
				onDoubleClickGeo
			});
			mapInstance = map;
		} catch (err) {
			mapError = err instanceof Error ? err.message : 'Error al inicializar WebGL/MapLibre.';
		}
	});

	$effect(() => {
		const targetKey = `${pmtilesFile}::${activeSourceLayer}::${cleanStyle ? 'clean' : 'tech'}`;
		const map = mapInstance;
		if (!map || targetKey === loadedStyleKey) return;
		loadedStyleKey = targetKey;
		appliedFilterKey = '__unset__';
		appliedStateKeys = [];
		map.setStyle(buildVectorChoroplethStyle(pmtilesFile, activeSourceLayer, { cleanStyle }));
	});

	$effect(() => {
		const map = mapInstance;
		void isolatedGeoIds;
		void isolatedPrefix;
		if (map && mapReady) applyScopeFilter(map);
	});

	$effect(() => {
		const map = mapInstance;
		const box = focusBbox;
		if (!map || !mapReady) return;
		if (box && box.length === 4 && box.every(Number.isFinite)) {
			map.fitBounds([[box[0], box[1]], [box[2], box[3]]], {
				padding: 64,
				maxZoom: 12.5,
				duration: 550
			});
			return;
		}
		if (focusGeoId) zoomToRenderedGeoId(map, focusGeoId);
	});

	$effect(() => {
		void records;
		void scale;
		void colorMode;
		void activeLisaFilter;
		void selectedGeoIds;
		void hoveredGeoId;
		void isolatedGeoIds;
		void isolatedPrefix;
		void focusBbox;
		void showLabels;
		void unit;
		if (mapReady) {
			syncFeatureStates();
			updateLabels();
		}
	});

	$effect(() => {
		if (!deckOverlay) return;
		deckOverlay.setProps({ layers: buildGeoArrowOverlayLayers(geoArrowTable, { kind: geoArrowKind }) });
	});

	$effect(() => {
		const map = mapInstance;
		if (!map || !cameraView) return;
		const cur = map.getCenter();
		const dz = Math.abs(map.getZoom() - cameraView.zoom);
		const dLon = Math.abs(cur.lng - cameraView.center[0]);
		const dLat = Math.abs(cur.lat - cameraView.center[1]);
		if (dz < 0.002 && dLon < 0.0005 && dLat < 0.0005) return;

		isApplyingExternalCamera = true;
		map.jumpTo({
			center: cameraView.center,
			zoom: cameraView.zoom,
			bearing: cameraView.bearing ?? 0,
			pitch: cameraView.pitch ?? 0
		});
		queueMicrotask(() => {
			isApplyingExternalCamera = false;
		});
	});

	onDestroy(() => {
		if (deckOverlay && mapInstance) {
			try {
				mapInstance.removeControl(deckOverlay as unknown as maplibregl.IControl);
			} catch {
				// noop
			}
		}
		mapInstance?.remove();
		mapInstance = null;
		deckOverlay = null;
	});
</script>

<div class={`relative w-full overflow-hidden rounded-xl border border-slate-200 bg-slate-100 ${heightClass}`}>
	{#if !mapReady && !mapError}
		<div class="pointer-events-none absolute inset-0 z-10">
			<MapSkeleton />
		</div>
	{/if}

	<div
		bind:this={mapContainer}
		role="region"
		aria-label={ariaLabel}
		class="h-full w-full focus-visible:outline-2 focus-visible:outline-teal-800"
	></div>

	{#if showLabels && projectedLabels.length > 0}
		<MapLabelsOverlay labels={projectedLabels} />
	{/if}

	<div class="absolute top-2.5 left-2.5 z-20 flex flex-wrap items-center gap-1.5">
		<button
			type="button"
			onclick={resetPeruView}
			class="rounded-md border border-slate-300 bg-white/95 px-2.5 py-1 text-xs font-semibold text-slate-800 shadow-xs hover:bg-white focus-visible:outline-2 focus-visible:outline-teal-800"
		>
			Encuadrar Perú
		</button>
		{#if !cleanStyle}
			<span class="rounded-md border border-slate-300/80 bg-white/90 px-2 py-1 font-mono text-[11px] text-slate-700">
				Capa: {activeSourceLayer}
			</span>
		{/if}
	</div>

	{#if tooltipInfo}
		<MapTooltip
			tooltip={tooltipInfo}
			containerWidth={mapContainer?.clientWidth ?? 560}
			containerHeight={mapContainer?.clientHeight ?? 480}
			{cleanStyle}
			{unit}
			{valueLabel}
			hasDoubleClickHandler={Boolean(onDoubleClickGeo)}
			{doubleClickHint}
		/>
	{/if}

	{#if mapError}
		<div
			role="alert"
			class="absolute inset-x-3 bottom-3 z-30 rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-900"
		>
			Aviso cartográfico: {mapError}
		</div>
	{/if}
</div>
