import type { AnalysisProvenance, GeoLevel, TerritoryMatch } from '$lib/api/types';
import { VALID_LEVELS, type QuipuBotChartPayload } from '$lib/state/url-state.svelte';

export interface HomeMapSyncPatch {
	dataset?: string;
	compare?: string | null;
	metric?: string;
	metricLabel?: string;
	unit?: string;
	level?: GeoLevel;
	geo?: string | null;
	focusGeoId?: string | null;
	isolatedGeoId?: string | null;
	filterPrefix?: string | null;
	focusBbox?: readonly [number, number, number, number] | null;
	focusCenter?: readonly [number, number] | null;
	focusContext?: {
		geo_id?: string;
		nombre?: string;
		geo_level?: string;
		nombre_prov?: string | null;
		nombre_dpto?: string | null;
	} | null;
	labelPoints?: Record<string, readonly [number, number]> | null;
	territoryCounts?: {
		pob_censada?: number | null;
		hogares?: number | null;
		viviendas_empadronadas?: number | null;
	} | null;
}

export interface VisualSchemaRow {
	label: string;
	value: number;
	geo_id?: string;
	num?: number | null;
	den?: number | null;
	value_from?: number | null;
	value_to?: number | null;
	geo_level?: string;
	nombre_prov?: string | null;
	nombre_dpto?: string | null;
}

export interface VisualSchemaResult extends Omit<QuipuBotChartPayload, 'rows'> {
	unit?: string;
	scope_type?: 'single' | 'collection';
	rows: VisualSchemaRow[];
}

export function isValidGeoLevel(value: unknown): value is GeoLevel {
	return typeof value === 'string' && (VALID_LEVELS as readonly string[]).includes(value);
}

export function parseCandidateArray(raw: unknown): TerritoryMatch[] {
	if (!Array.isArray(raw)) return [];
	return raw
		.filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
		.map((item) => {
			const gid = String(item.geo_id ?? '');
			const dpto =
				typeof item.nombre_dpto === 'string'
					? item.nombre_dpto
					: typeof item.departamento === 'string'
						? item.departamento
						: null;
			const prov =
				typeof item.nombre_prov === 'string'
					? item.nombre_prov
					: typeof item.provincia === 'string'
						? item.provincia
						: null;
			return {
				geo_id: gid,
				parent_geo_id: typeof item.parent_geo_id === 'string' ? item.parent_geo_id : null,
				geo_level: String(item.geo_level ?? 'distrito'),
				codigo: String(item.codigo ?? item.codigo_ubigeo ?? (gid.split(':')[1] ?? gid)),
				nombre: String(item.nombre ?? gid),
				nombre_dpto: dpto,
				nombre_prov: prov,
				score: typeof item.score === 'number' ? item.score : 1
			};
		})
		.filter((cand) => cand.geo_id.length > 0);
}

export function parseChartPayload(
	payload: Record<string, unknown>,
	provenance?: AnalysisProvenance | null
): QuipuBotChartPayload | null {
	if (!Array.isArray(payload.rows)) return null;
	const rows: QuipuBotChartPayload['rows'] = [];
	for (const item of payload.rows) {
		if (!item || typeof item !== 'object') continue;
		const rec = item as Record<string, unknown>;
		const rawVal =
			typeof rec.value === 'number'
				? rec.value
				: typeof rec.delta_pp === 'number'
					? rec.delta_pp
					: typeof rec.eb_rate === 'number'
						? rec.eb_rate
						: typeof rec.val_2025 === 'number'
							? rec.val_2025
							: null;
		if (rawVal === null || !Number.isFinite(rawVal)) continue;
		rows.push({
			label: String(rec.label ?? rec.nombre ?? rec.geo_id ?? ''),
			value: rawVal,
			geo_id: typeof rec.geo_id === 'string' ? rec.geo_id : undefined
		});
	}
	if (rows.length === 0) return null;
	return {
		title:
			typeof payload.title === 'string'
				? payload.title
				: `Gráfico: ${String(payload.metric_id ?? payload.operation ?? 'Resultado INEI')}`,
		metric_id: typeof payload.metric_id === 'string' ? payload.metric_id : null,
		dataset_id: typeof payload.dataset_id === 'string' ? payload.dataset_id : null,
		rows,
		provenance: provenance ?? null
	};
}

export function parseSchemaPayload(payload: Record<string, unknown>): VisualSchemaResult | null {
	if (!Array.isArray(payload.rows)) return null;
	const rows: VisualSchemaRow[] = [];
	for (const item of payload.rows) {
		if (!item || typeof item !== 'object') continue;
		const rec = item as Record<string, unknown>;
		const rawVal =
			typeof rec.value === 'number'
				? rec.value
				: typeof rec.delta_pp === 'number'
					? rec.delta_pp
					: typeof rec.display_value === 'number'
						? rec.display_value
						: null;
		if (rawVal === null || !Number.isFinite(rawVal)) continue;
		rows.push({
			label: String(rec.label ?? rec.nombre ?? rec.geo_id ?? ''),
			value: rawVal,
			geo_id: typeof rec.geo_id === 'string' ? rec.geo_id : undefined,
			num: typeof rec.num === 'number' ? rec.num : null,
			den: typeof rec.den === 'number' ? rec.den : null,
			value_from: typeof rec.value_from === 'number' ? rec.value_from : null,
			value_to: typeof rec.value_to === 'number' ? rec.value_to : null,
			geo_level: typeof rec.geo_level === 'string' ? rec.geo_level : undefined,
			nombre_prov: typeof rec.nombre_prov === 'string' ? rec.nombre_prov : null,
			nombre_dpto: typeof rec.nombre_dpto === 'string' ? rec.nombre_dpto : null
		});
	}
	if (rows.length === 0) return null;
	return {
		title:
			typeof payload.title === 'string'
				? payload.title
				: `Gráfica · ${String(payload.metric_id ?? payload.operation ?? 'Resultado INEI')}`,
		metric_id: typeof payload.metric_id === 'string' ? payload.metric_id : null,
		dataset_id: typeof payload.dataset_id === 'string' ? payload.dataset_id : null,
		unit: typeof payload.unit === 'string' ? payload.unit : undefined,
		scope_type: payload.scope_type === 'single' ? 'single' : 'collection',
		rows
	};
}

export function parsePoint(raw: unknown): readonly [number, number] | null {
	if (!Array.isArray(raw) || raw.length !== 2) return null;
	const lon = Number(raw[0]);
	const lat = Number(raw[1]);
	if (!Number.isFinite(lon) || !Number.isFinite(lat)) return null;
	return [lon, lat];
}

export function parseLabelPoints(raw: unknown): Record<string, readonly [number, number]> | null {
	if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
	const out: Record<string, readonly [number, number]> = {};
	let count = 0;
	for (const [gid, coords] of Object.entries(raw as Record<string, unknown>)) {
		const pt = parsePoint(coords);
		if (pt) {
			out[gid] = pt;
			count += 1;
		}
	}
	return count > 0 ? out : null;
}

export function parseBbox(raw: unknown): readonly [number, number, number, number] | null {
	if (!Array.isArray(raw) || raw.length !== 4) return null;
	const nums = raw.map(Number);
	if (nums.some((n) => !Number.isFinite(n))) return null;
	return [nums[0], nums[1], nums[2], nums[3]];
}

export function buildMapSyncPatch(payload: Record<string, unknown>): HomeMapSyncPatch {
	const harmonized = Boolean(payload.harmonized);
	const datasetA = typeof payload.dataset_a === 'string' ? payload.dataset_a : undefined;
	const datasetB = typeof payload.dataset_b === 'string' ? payload.dataset_b : undefined;
	const focusGeoId =
		typeof payload.focus_geo_id === 'string' && payload.focus_geo_id ? payload.focus_geo_id : null;
	const isolatedGeoId =
		typeof payload.isolated_geo_id === 'string' && payload.isolated_geo_id
			? payload.isolated_geo_id
			: null;
	const filterPrefix =
		typeof payload.filter_prefix === 'string' && payload.filter_prefix
			? payload.filter_prefix
			: null;
	const rawCtx =
		payload.focus_context && typeof payload.focus_context === 'object'
			? (payload.focus_context as Record<string, unknown>)
			: null;
	const rawCounts =
		payload.territory_counts && typeof payload.territory_counts === 'object'
			? (payload.territory_counts as Record<string, unknown>)
			: null;

	return {
		dataset: datasetA ?? (typeof payload.dataset_id === 'string' ? payload.dataset_id : undefined),
		compare: harmonized || Boolean(datasetA && datasetB) ? (datasetB ?? 'censo_2025') : null,
		metric: typeof payload.metric_id === 'string' ? payload.metric_id : undefined,
		metricLabel: typeof payload.metric_label === 'string' ? payload.metric_label : undefined,
		unit: typeof payload.unit === 'string' ? payload.unit : undefined,
		level: isValidGeoLevel(payload.geo_level) ? payload.geo_level : undefined,
		geo:
			'parent_geo_id' in payload
				? typeof payload.parent_geo_id === 'string' && payload.parent_geo_id
					? payload.parent_geo_id
					: null
				: undefined,
		focusGeoId,
		isolatedGeoId,
		filterPrefix,
		focusBbox: parseBbox(payload.focus_bbox),
		focusCenter: parsePoint(payload.focus_center),
		focusContext: rawCtx
			? {
					geo_id: typeof rawCtx.geo_id === 'string' ? rawCtx.geo_id : undefined,
					nombre: typeof rawCtx.nombre === 'string' ? rawCtx.nombre : undefined,
					geo_level: typeof rawCtx.geo_level === 'string' ? rawCtx.geo_level : undefined,
					nombre_prov: typeof rawCtx.nombre_prov === 'string' ? rawCtx.nombre_prov : null,
					nombre_dpto: typeof rawCtx.nombre_dpto === 'string' ? rawCtx.nombre_dpto : null
				}
			: undefined,
		labelPoints: parseLabelPoints(payload.label_points),
		territoryCounts: rawCounts
			? {
					pob_censada: typeof rawCounts.pob_censada === 'number' ? rawCounts.pob_censada : null,
					hogares: typeof rawCounts.hogares === 'number' ? rawCounts.hogares : null,
					viviendas_empadronadas:
						typeof rawCounts.viviendas_empadronadas === 'number'
							? rawCounts.viviendas_empadronadas
							: null
				}
			: undefined
	};
}
