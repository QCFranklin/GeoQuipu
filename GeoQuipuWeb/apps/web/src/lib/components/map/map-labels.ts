import type maplibregl from 'maplibre-gl';
import type { LisaClusterCode } from '$lib/color/scales';
import { formatMetricValue, formatPpDelta } from '$lib/format';

export interface MapFeatureDatum {
	geo_id: string;
	nombre?: string | null;
	lon?: number | null;
	lat?: number | null;
	value: number | null;
	ci_low?: number | null;
	ci_high?: number | null;
	n?: number | null;
	suppressed?: boolean;
	lowReliability?: boolean;
	lisa_cluster?: LisaClusterCode | null;
	subtitle?: string | null;
	sharePct?: number | null;
	changePct?: number | null;
	detailLines?: ReadonlyArray<{ label: string; value: string }>;
}

export interface ProjectedMapLabel {
	geoId: string;
	nombre: string;
	valueText: string | null;
	subText: string | null;
	x: number;
	y: number;
	isSingle: boolean;
}

export interface MapCameraView {
	center: [number, number];
	zoom: number;
	bearing?: number;
	pitch?: number;
}

export interface MapTooltipInfo {
	x: number;
	y: number;
	geoId: string;
	nombre: string;
	datum: MapFeatureDatum | null;
}

export function extractCoordsCenter(coords: unknown): [number, number] | null {
	let minLng = Infinity;
	let minLat = Infinity;
	let maxLng = -Infinity;
	let maxLat = -Infinity;
	const visit = (node: unknown): void => {
		if (!Array.isArray(node) || node.length === 0) return;
		if (typeof node[0] === 'number' && typeof node[1] === 'number') {
			const lng = node[0];
			const lat = node[1];
			if (lng < minLng) minLng = lng;
			if (lat < minLat) minLat = lat;
			if (lng > maxLng) maxLng = lng;
			if (lat > maxLat) maxLat = lat;
			return;
		}
		for (const item of node) visit(item);
	};
	visit(coords);
	if (!Number.isFinite(minLng) || !Number.isFinite(maxLat)) return null;
	return [(minLng + maxLng) / 2, (minLat + maxLat) / 2];
}

export interface ComputeLabelsInput {
	map: maplibregl.Map;
	container: HTMLElement;
	records: ReadonlyArray<MapFeatureDatum>;
	selectedGeoIds: ReadonlyArray<string>;
	focusGeoId: string | null;
	isolatedGeoIds: ReadonlyArray<string> | null;
	isolatedPrefix: string | null;
	focusBbox: readonly [number, number, number, number] | null;
	cleanStyle: boolean;
	unit: string;
	renderedCentersCache: Record<string, [number, number]>;
}

export function computeProjectedLabels({
	map,
	container,
	records,
	selectedGeoIds,
	focusGeoId,
	isolatedGeoIds,
	isolatedPrefix,
	focusBbox,
	cleanStyle,
	unit,
	renderedCentersCache
}: ComputeLabelsInput): ProjectedMapLabel[] {
	const isolatedSet =
		isolatedGeoIds && isolatedGeoIds.length > 0 ? new Set(isolatedGeoIds) : null;
	const visible = records.filter((r) => {
		if (isolatedSet) return isolatedSet.has(r.geo_id);
		if (isolatedPrefix) return r.geo_id.startsWith(isolatedPrefix);
		return true;
	});
	if (visible.length === 0) return [];

	const isSingle = visible.length === 1;
	const needsFallback = visible.some((r) => r.lon == null || r.lat == null);
	if (needsFallback && map.getLayer('gq-choropleth-fill')) {
		const rendered = map.queryRenderedFeatures({ layers: ['gq-choropleth-fill'] });
		for (const feat of rendered) {
			const gid = String(feat.properties?.geo_id ?? feat.id ?? '');
			if (!gid || Object.hasOwn(renderedCentersCache, gid)) continue;
			if (feat.geometry && 'coordinates' in feat.geometry) {
				const c = extractCoordsCenter(feat.geometry.coordinates);
				if (c) renderedCentersCache[gid] = c;
			}
		}
	}

	const width = container.clientWidth || 800;
	const height = container.clientHeight || 560;
	const bottomSafe = cleanStyle ? 185 : 44;
	const sorted = [...visible].sort((a, b) => {
		const aSel = selectedGeoIds.includes(a.geo_id) || focusGeoId === a.geo_id ? 1 : 0;
		const bSel = selectedGeoIds.includes(b.geo_id) || focusGeoId === b.geo_id ? 1 : 0;
		if (aSel !== bSel) return bSel - aSel;
		const aVal = a.value ?? a.n ?? -Infinity;
		const bVal = b.value ?? b.n ?? -Infinity;
		return bVal - aVal;
	});

	const placed: Array<{ x1: number; y1: number; x2: number; y2: number }> = [];
	const next: ProjectedMapLabel[] = [];

	for (const item of sorted) {
		let lon = item.lon ?? null;
		let lat = item.lat ?? null;
		if (lon === null || lat === null) {
			const cached = renderedCentersCache[item.geo_id];
			if (cached) {
				lon = cached[0];
				lat = cached[1];
			} else if (isSingle && focusBbox && focusBbox.length === 4) {
				lon = (focusBbox[0] + focusBbox[2]) / 2;
				lat = (focusBbox[1] + focusBbox[3]) / 2;
			}
		}
		if (lon === null || lat === null || !Number.isFinite(lon) || !Number.isFinite(lat)) {
			continue;
		}

		const pt = map.project([lon, lat]);
		const x = isSingle ? Math.min(Math.max(pt.x, 96), width - 96) : pt.x;
		const y = isSingle ? Math.min(Math.max(pt.y, 72), height - bottomSafe) : pt.y;
		if (!isSingle && (x < 44 || x > width - 44 || y < 44 || y > height - bottomSafe)) {
			continue;
		}

		const nombre = String(item.nombre || item.geo_id).replace(/^Provincia Constitucional del /i, '');
		const hasValue = item.value !== null && item.value !== undefined && !item.suppressed;
		const valueText = hasValue
			? unit === 'pp'
				? formatPpDelta(item.value)
				: formatMetricValue(item.value, unit)
			: null;
		const firstDetail =
			isSingle && item.detailLines && item.detailLines.length > 0
				? `${item.detailLines[0].value} ${item.detailLines[0].label.toLowerCase()}`
				: null;

		const boxW = Math.min(
			180,
			Math.max(54, (nombre.length + (valueText ? valueText.length + 2 : 0)) * 5.8 + 14)
		);
		const boxH = isSingle ? 52 : 18;
		const box = {
			x1: x - boxW / 2 - 2,
			y1: y - boxH / 2 - 2,
			x2: x + boxW / 2 + 2,
			y2: y + boxH / 2 + 2
		};

		if (!isSingle) {
			const collides = placed.some(
				(b) => box.x1 < b.x2 && box.x2 > b.x1 && box.y1 < b.y2 && box.y2 > b.y1
			);
			if (collides) continue;
		}
		placed.push(box);
		next.push({
			geoId: item.geo_id,
			nombre,
			valueText,
			subText: firstDetail,
			x,
			y,
			isSingle
		});
		if (!isSingle && next.length >= 28) break;
	}
	return next;
}
