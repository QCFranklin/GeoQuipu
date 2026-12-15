import type maplibregl from 'maplibre-gl';
import { SvelteMap, SvelteSet } from 'svelte/reactivity';
import {
	LISA_CLUSTER_COLORS,
	NODATA_FILL_COLOR,
	SUPPRESSED_FILL_COLOR,
	type ChoroplethScale,
	type LisaClusterCode
} from '$lib/color/scales';
import { extractCoordsCenter, type MapFeatureDatum, type MapTooltipInfo } from './map-labels';

export const PERU_CENTER: [number, number] = [-74.85, -9.2];
export const PERU_DEFAULT_ZOOM = 4.65;
export const VECTOR_SOURCE_ID = 'inei-vector';
const FILTERABLE_LAYERS = [
	'gq-choropleth-fill',
	'gq-choropleth-outline',
	'gq-low-reliability-outline'
] as const;

export function minZoomForSource(
	file: string,
	layer: 'departamento' | 'provincia' | 'distrito'
): number {
	if (layer === 'distrito' || file.includes('harm_')) return 5.0;
	return 4.0;
}

export function resolveFillColor(
	datum: MapFeatureDatum | undefined,
	params: {
		cleanStyle: boolean;
		colorMode: 'choropleth' | 'lisa';
		activeLisaFilter: LisaClusterCode | null;
		scale: ChoroplethScale | null;
	}
): string {
	if (!datum) return params.cleanStyle ? '#dcebed' : NODATA_FILL_COLOR;
	if (datum.suppressed) return SUPPRESSED_FILL_COLOR;
	if (params.colorMode === 'lisa') {
		const code = datum.lisa_cluster ?? 'NS';
		if (params.activeLisaFilter && code !== params.activeLisaFilter) return '#f1f5f9';
		return LISA_CLUSTER_COLORS[code] ?? LISA_CLUSTER_COLORS.NS;
	}
	if (!params.scale) return params.cleanStyle ? '#b8d7db' : '#0f766e';
	return params.scale.colorFor(datum.value, datum.suppressed ? 'suppressed' : null);
}

export function syncMapFeatureStates(params: {
	map: maplibregl.Map | null;
	records: ReadonlyArray<MapFeatureDatum>;
	recordMap: SvelteMap<string, MapFeatureDatum>;
	activeSourceLayer: string;
	selectedGeoIds: ReadonlyArray<string>;
	hoveredGeoId: string | null;
	currentHoveredFeatureId: string | null;
	appliedStateKeys: Array<{ sourceLayer: string; id: string }>;
	cleanStyle: boolean;
	colorMode: 'choropleth' | 'lisa';
	activeLisaFilter: LisaClusterCode | null;
	scale: ChoroplethScale | null;
}): Array<{ sourceLayer: string; id: string }> {
	const {
		map,
		records,
		recordMap,
		activeSourceLayer,
		selectedGeoIds,
		hoveredGeoId,
		currentHoveredFeatureId,
		appliedStateKeys
	} = params;
	if (!map || !map.getSource(VECTOR_SOURCE_ID) || !map.getLayer('gq-choropleth-fill')) {
		return appliedStateKeys;
	}

	for (const prev of appliedStateKeys) {
		try {
			map.removeFeatureState({
				source: VECTOR_SOURCE_ID,
				sourceLayer: prev.sourceLayer,
				id: prev.id
			});
		} catch {
			// Ignorar si cambió la capa vectorial
		}
	}

	const nextKeys: Array<{ sourceLayer: string; id: string }> = [];
	const selectedSet = new SvelteSet(selectedGeoIds);
	const hoverTarget = hoveredGeoId ?? currentHoveredFeatureId;

	for (const datum of records) {
		const gid = datum.geo_id;
		map.setFeatureState(
			{ source: VECTOR_SOURCE_ID, sourceLayer: activeSourceLayer, id: gid },
			{
				fillColor: resolveFillColor(datum, params),
				suppressed: Boolean(datum.suppressed),
				lowReliability: Boolean(datum.lowReliability),
				selected: selectedSet.has(gid),
				hovered: hoverTarget === gid
			}
		);
		nextKeys.push({ sourceLayer: activeSourceLayer, id: gid });
	}

	for (const gid of selectedSet) {
		if (!recordMap.has(gid)) {
			map.setFeatureState(
				{ source: VECTOR_SOURCE_ID, sourceLayer: activeSourceLayer, id: gid },
				{ selected: true, hovered: hoverTarget === gid }
			);
			nextKeys.push({ sourceLayer: activeSourceLayer, id: gid });
		}
	}
	return nextKeys;
}

export function applyMapScopeFilter(
	map: maplibregl.Map,
	isolatedGeoIds: ReadonlyArray<string> | null,
	isolatedPrefix: string | null,
	appliedFilterKey: string
): string {
	let filterExpr: maplibregl.FilterSpecification | null = null;
	if (isolatedGeoIds && isolatedGeoIds.length > 0) {
		filterExpr = ['in', ['get', 'geo_id'], ['literal', [...isolatedGeoIds]]];
	} else if (isolatedPrefix) {
		filterExpr = ['==', ['slice', ['get', 'geo_id'], 0, isolatedPrefix.length], isolatedPrefix];
	}
	const nextFilterKey = JSON.stringify(filterExpr);
	if (nextFilterKey === appliedFilterKey) return appliedFilterKey;

	let appliedAny = false;
	for (const layerId of FILTERABLE_LAYERS) {
		if (map.getLayer(layerId)) {
			map.setFilter(layerId, filterExpr);
			appliedAny = true;
		}
	}
	return appliedAny ? nextFilterKey : appliedFilterKey;
}

export function setVectorHoverState(
	map: maplibregl.Map,
	sourceLayer: string,
	id: string,
	hovered: boolean
): void {
	try {
		map.setFeatureState({ source: VECTOR_SOURCE_ID, sourceLayer, id }, { hovered });
	} catch {
		// noop
	}
}

export function zoomToRenderedGeoId(map: maplibregl.Map, gid: string): void {
	if (!gid || !map.getLayer('gq-choropleth-fill')) return;
	const feats = map.queryRenderedFeatures({
		layers: ['gq-choropleth-fill'],
		filter: ['==', ['get', 'geo_id'], gid]
	});
	if (!feats.length) return;
	const firstCenter = feats
		.map((f) => (f.geometry && 'coordinates' in f.geometry ? extractCoordsCenter(f.geometry.coordinates) : null))
		.find((c): c is [number, number] => c !== null);
	if (!firstCenter) return;

	let minLng = Infinity;
	let minLat = Infinity;
	let maxLng = -Infinity;
	let maxLat = -Infinity;
	const expand = (node: unknown): void => {
		if (!Array.isArray(node) || node.length === 0) return;
		if (typeof node[0] === 'number' && typeof node[1] === 'number') {
			if (node[0] < minLng) minLng = node[0];
			if (node[1] < minLat) minLat = node[1];
			if (node[0] > maxLng) maxLng = node[0];
			if (node[1] > maxLat) maxLat = node[1];
			return;
		}
		for (const item of node) expand(item);
	};
	for (const f of feats) {
		if (f.geometry && 'coordinates' in f.geometry) expand(f.geometry.coordinates);
	}
	if (Number.isFinite(minLng) && Number.isFinite(maxLat)) {
		map.fitBounds([[minLng, minLat], [maxLng, maxLat]], { padding: 80, maxZoom: 7.4, duration: 550 });
	}
}

export function bindVectorMapInteractions(
	map: maplibregl.Map,
	callbacks: {
		getSourceLayer: () => string;
		getDatum: (gid: string) => MapFeatureDatum | null;
		getCurrentHoverId: () => string | null;
		setCurrentHoverId: (gid: string | null) => void;
		setTooltip: (info: MapTooltipInfo | null) => void;
		onHoverGeo?: (gid: string | null) => void;
		onSelectGeo?: (gid: string, multi: boolean) => void;
		onDoubleClickGeo?: (gid: string) => void;
	}
): void {
	map.on('mousemove', 'gq-choropleth-fill', (e) => {
		const feat = e.features?.[0];
		if (!feat) return;
		const props = feat.properties ?? {};
		const gid = String(props.geo_id ?? feat.id ?? '');
		if (!gid) return;

		const prev = callbacks.getCurrentHoverId();
		const layer = callbacks.getSourceLayer();
		if (prev && prev !== gid) setVectorHoverState(map, layer, prev, false);
		callbacks.setCurrentHoverId(gid);
		setVectorHoverState(map, layer, gid, true);
		map.getCanvas().style.cursor = 'pointer';
		callbacks.onHoverGeo?.(gid);

		const datum = callbacks.getDatum(gid);
		callbacks.setTooltip({
			x: e.point.x,
			y: e.point.y,
			geoId: gid,
			nombre: datum?.nombre || String(props.nombre ?? gid),
			datum
		});
	});

	map.on('mouseleave', 'gq-choropleth-fill', () => {
		const prev = callbacks.getCurrentHoverId();
		if (prev) setVectorHoverState(map, callbacks.getSourceLayer(), prev, false);
		callbacks.setCurrentHoverId(null);
		map.getCanvas().style.cursor = '';
		callbacks.setTooltip(null);
		callbacks.onHoverGeo?.(null);
	});

	map.on('click', 'gq-choropleth-fill', (e) => {
		const feat = e.features?.[0];
		if (!feat) return;
		const gid = String((feat.properties ?? {}).geo_id ?? feat.id ?? '');
		if (!gid) return;
		const multi = Boolean(
			e.originalEvent.shiftKey || e.originalEvent.ctrlKey || e.originalEvent.metaKey
		);
		callbacks.onSelectGeo?.(gid, multi);
	});

	map.on('dblclick', 'gq-choropleth-fill', (e) => {
		if (!callbacks.onDoubleClickGeo) return;
		e.preventDefault();
		const feat = e.features?.[0];
		if (!feat) return;
		const gid = String((feat.properties ?? {}).geo_id ?? feat.id ?? '');
		if (gid) callbacks.onDoubleClickGeo(gid);
	});
}
