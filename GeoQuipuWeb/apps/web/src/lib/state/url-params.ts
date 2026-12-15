import type { AnalysisProvenance, GeoLevel } from '$lib/api/types';

export const VALID_DATASETS = ['censo_2017', 'censo_2025'] as const;
export const VALID_LEVELS: readonly GeoLevel[] = [
	'pais',
	'departamento',
	'provincia',
	'distrito',
	'centro_poblado',
	'zona',
	'manzana'
];
export const DEFAULT_METRIC_ID = 'pob_analfabetismo_15mas';
export const DEFAULT_DATASET_ID = 'censo_2017';
export const DEFAULT_LEVEL: GeoLevel = 'departamento';

export type ClassificationMethod = 'quantiles' | 'equal_interval' | 'jenks';
export type CrosswalkMode = 'fronteras_constantes' | 'reasignacion_espacial';

export interface UrlAppParams {
	dataset: string;
	metric: string;
	level: GeoLevel;
	geo: string | null;
	compare: string | null;
	mode: string | null;
}

export interface QuipuBotChartPayload {
	title: string;
	metric_id?: string | null;
	dataset_id?: string | null;
	rows: Array<{ label: string; value: number; geo_id?: string }>;
	provenance?: AnalysisProvenance | null;
}

/**
 * Resuelve la métrica inicial según la ruta activa cuando no hay `metric` explícita en la URL.
 */
export function defaultMetricForPath(pathname?: string): string {
	if (!pathname) return DEFAULT_METRIC_ID;
	if (pathname.startsWith('/explorar') || pathname.startsWith('/comparar')) {
		return 'agg_pob_censada';
	}
	if (pathname.startsWith('/laboratorio')) {
		return 'agg_hogares_sobre_pob';
	}
	return DEFAULT_METRIC_ID;
}

/**
 * Parsea `URLSearchParams` en estado URL tipado y validado (`dataset`, `metric`, `level`, `geo`, `compare`, `mode`).
 */
export function parseUrlParams(
	search: string | URLSearchParams,
	pathname?: string
): UrlAppParams {
	const sp = typeof search === 'string' ? new URLSearchParams(search) : search;

	const rawDs = sp.get('dataset');
	const dataset =
		rawDs && (VALID_DATASETS as readonly string[]).includes(rawDs) ? rawDs : DEFAULT_DATASET_ID;

	const rawLevel = sp.get('level') as GeoLevel | null;
	const level: GeoLevel =
		rawLevel && (VALID_LEVELS as readonly string[]).includes(rawLevel)
			? rawLevel
			: DEFAULT_LEVEL;

	const rawMetric = sp.get('metric')?.trim();
	const metric = rawMetric || defaultMetricForPath(pathname);

	const rawGeo = sp.get('geo')?.trim();
	const geo = rawGeo || null;

	const rawCompare = sp.get('compare')?.trim();
	const compare = rawCompare || null;

	const rawMode = sp.get('mode')?.trim();
	let mode: string | null = rawMode || null;
	if (!mode && pathname) {
		if (pathname.startsWith('/explorar')) mode = 'explorar';
		else if (pathname.startsWith('/laboratorio')) mode = 'laboratorio';
		else if (pathname.startsWith('/comparar')) mode = 'comparar';
		else if (pathname.startsWith('/metodologia')) mode = 'metodologia';
		else if (pathname.startsWith('/territorio')) mode = 'territorio';
		else if (pathname.startsWith('/acerca')) mode = 'acerca';
	}

	return { dataset, metric, level, geo, compare, mode };
}

/**
 * Construye una URL destino preservando `dataset`, `metric`, `level`, `geo` y `compare` entre vistas.
 */
export function buildModeHref(
	targetPath: string,
	patch: Partial<UrlAppParams> = {},
	currentSearch?: string | URLSearchParams
): string {
	const base = parseUrlParams(currentSearch ?? '', targetPath);
	const merged: UrlAppParams = {
		dataset: patch.dataset ?? base.dataset,
		metric: patch.metric ?? base.metric,
		level: patch.level ?? base.level,
		geo: patch.geo !== undefined ? patch.geo : base.geo,
		compare: patch.compare !== undefined ? patch.compare : base.compare,
		mode: patch.mode !== undefined ? patch.mode : base.mode
	};

	const qs = new URLSearchParams();
	qs.set('dataset', merged.dataset);
	qs.set('metric', merged.metric);
	qs.set('level', merged.level);
	if (merged.geo) qs.set('geo', merged.geo);
	if (merged.compare) qs.set('compare', merged.compare);
	if (merged.mode) qs.set('mode', merged.mode);
	const serialized = qs.toString();
	return serialized ? `${targetPath}?${serialized}` : targetPath;
}

/**
 * Convierte un `geo_id` canónico (`dist:150101`, `pais:PER`) en slug URL seguro para rutas SSG
 * multiplataforma (evita `:` en sistemas de archivos Windows NTFS).
 */
export function toTerritorySlug(geoId: string): string {
	return encodeURIComponent(geoId.trim().replaceAll(':', '-'));
}

/**
 * Reconstruye un `geo_id` canónico desde `/territorio/[geoId]`, aceptando tanto slugs con `-`
 * como identificadores codificados con `:`.
 */
export function fromTerritorySlug(slug: string): string {
	const decoded = decodeURIComponent(slug).trim();
	if (decoded.includes(':')) return decoded;
	return decoded.replaceAll('-', ':');
}

export function buildTerritoryHref(geoId: string): string {
	return `/territorio/${toTerritorySlug(geoId)}`;
}
