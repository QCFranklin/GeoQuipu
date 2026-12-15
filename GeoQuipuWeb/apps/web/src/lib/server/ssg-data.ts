import catalogJson from '$lib/generated/catalog.json';
import territoriesJson from '$lib/generated/territories.json';
import type { DatasetInfo, MetricDetail, MetricSummaryItem } from '$lib/api/types';

export interface SsgCatalogSnapshot {
	generated_at: string;
	release_id: string;
	datasets: DatasetInfo[];
	metrics: MetricSummaryItem[];
	metric_details: Record<string, MetricDetail>;
	notes: Record<string, string>;
}

export interface SsgTerritoryEntry {
	geo_id: string;
	parent_geo_id: string | null;
	geo_level: string;
	codigo: string;
	ubigeo: string | null;
	nombre: string;
	nombre_dpto: string | null;
	nombre_prov: string | null;
	nombre_dist: string | null;
	lon: number | null;
	lat: number | null;
	area_km2: number | null;
	pob_censada: number | null;
	hogares: number | null;
	viviendas_empadronadas: number | null;
	source_mode: string;
}

export interface SsgTerritoriesSnapshot {
	generated_at: string;
	release_id: string;
	all_geo_ids: string[];
	totals_by_dataset: Record<string, SsgTerritoryEntry>;
	by_dataset: Record<string, SsgTerritoryEntry[]>;
}

const catalogData = catalogJson as unknown as SsgCatalogSnapshot;
const territoriesData = territoriesJson as unknown as SsgTerritoriesSnapshot;

const byDatasetMap = new Map<string, Map<string, SsgTerritoryEntry>>();
const childrenByDatasetMap = new Map<string, Map<string, SsgTerritoryEntry[]>>();

for (const [datasetId, entries] of Object.entries(territoriesData.by_dataset)) {
	const idMap = new Map<string, SsgTerritoryEntry>();
	const childMap = new Map<string, SsgTerritoryEntry[]>();
	for (const entry of entries) {
		idMap.set(entry.geo_id, entry);
		if (entry.parent_geo_id) {
			const bucket = childMap.get(entry.parent_geo_id);
			if (bucket) {
				bucket.push(entry);
			} else {
				childMap.set(entry.parent_geo_id, [entry]);
			}
		}
	}
	byDatasetMap.set(datasetId, idMap);
	childrenByDatasetMap.set(datasetId, childMap);
}

export function getSsgCatalog(): SsgCatalogSnapshot {
	return catalogData;
}

export function getSsgMetricDetail(metricId: string): MetricDetail | null {
	return catalogData.metric_details[metricId] ?? null;
}

export function getSsgTerritoriesSnapshot(): SsgTerritoriesSnapshot {
	return territoriesData;
}

export function getSsgAllGeoIds(): string[] {
	return territoriesData.all_geo_ids;
}

export function getSsgKeyPrerenderGeoIds(): string[] {
	const picked = new Set<string>(['pais:PER']);
	for (const entries of Object.values(territoriesData.by_dataset)) {
		for (const item of entries) {
			if (
				item.geo_level === 'pais' ||
				item.geo_level === 'departamento' ||
				item.geo_level === 'provincia'
			) {
				picked.add(item.geo_id);
			}
		}
	}
	// Añadir capitales y distritos emblemáticos para enriquecer SSG inicial
	for (const gid of ['dist:150101', 'dist:150122', 'dist:080101', 'dist:040101', 'dist:130101']) {
		if (byDatasetMap.get('censo_2017')?.has(gid) || byDatasetMap.get('censo_2025')?.has(gid)) {
			picked.add(gid);
		}
	}
	return Array.from(picked).sort();
}

export interface SsgTerritoryProfileView {
	geoId: string;
	datasetId: string;
	entry: SsgTerritoryEntry;
	ancestors: SsgTerritoryEntry[];
	children: SsgTerritoryEntry[];
	departmentalRef: SsgTerritoryEntry | null;
	nationalRef: SsgTerritoryEntry | null;
	comparisonEntries: Record<string, SsgTerritoryEntry | null>;
}

export function getSsgTerritoryProfile(
	geoId: string,
	preferredDataset = 'censo_2025'
): SsgTerritoryProfileView | null {
	const order = [preferredDataset, 'censo_2025', 'censo_2017'];
	let activeDataset: string | null = null;
	let entry: SsgTerritoryEntry | null = null;

	for (const ds of order) {
		const candidate = byDatasetMap.get(ds)?.get(geoId);
		if (candidate) {
			activeDataset = ds;
			entry = candidate;
			break;
		}
	}

	if (!activeDataset || !entry) {
		return null;
	}

	const idMap = byDatasetMap.get(activeDataset)!;
	const childMap = childrenByDatasetMap.get(activeDataset)!;

	const ancestors: SsgTerritoryEntry[] = [];
	const seen = new Set<string>([entry.geo_id]);
	let current: SsgTerritoryEntry | undefined = entry;
	while (current?.parent_geo_id && !seen.has(current.parent_geo_id)) {
		const parent = idMap.get(current.parent_geo_id);
		if (!parent) break;
		ancestors.push(parent);
		seen.add(parent.geo_id);
		current = parent;
	}
	ancestors.reverse();

	const children = [...(childMap.get(entry.geo_id) ?? [])].sort((a, b) =>
		a.nombre.localeCompare(b.nombre, 'es-PE')
	);
	const departmentalRef =
		ancestors.find((a) => a.geo_level === 'departamento') ??
		(entry.geo_level === 'departamento' ? entry : null);
	const nationalRef = idMap.get('pais:PER') ?? territoriesData.totals_by_dataset[activeDataset] ?? null;

	const comparisonEntries: Record<string, SsgTerritoryEntry | null> = {};
	for (const ds of Object.keys(territoriesData.by_dataset)) {
		comparisonEntries[ds] = byDatasetMap.get(ds)?.get(geoId) ?? null;
	}

	return {
		geoId,
		datasetId: activeDataset,
		entry,
		ancestors,
		children,
		departmentalRef,
		nationalRef,
		comparisonEntries
	};
}

export interface SsgDatasetCountsSummary {
	datasetId: string;
	pobCensada: number;
	hogares: number;
	viviendas: number;
	departamentos: number;
	provincias: number;
	distritos: number;
}

export interface SsgMethodologySummary {
	datasets: Record<string, SsgDatasetCountsSummary>;
	comparability: { exacta: number; homologada: number; no_comparable: number };
	domains: Array<{ domain: string; count: number }>;
}

export function getSsgMethodologySummary(): SsgMethodologySummary {
	const datasets: Record<string, SsgDatasetCountsSummary> = {};
	for (const [dsId, entries] of Object.entries(territoriesData.by_dataset)) {
		const tot = territoriesData.totals_by_dataset[dsId];
		let departamentos = 0;
		let provincias = 0;
		let distritos = 0;
		for (const e of entries) {
			if (e.geo_level === 'departamento') departamentos += 1;
			else if (e.geo_level === 'provincia') provincias += 1;
			else if (e.geo_level === 'distrito') distritos += 1;
		}
		datasets[dsId] = {
			datasetId: dsId,
			pobCensada: tot?.pob_censada ?? 0,
			hogares: tot?.hogares ?? 0,
			viviendas: tot?.viviendas_empadronadas ?? 0,
			departamentos,
			provincias,
			distritos
		};
	}

	const domainMap = new Map<string, number>();
	let exacta = 0;
	let homologada = 0;
	let no_comparable = 0;
	for (const m of catalogData.metrics) {
		domainMap.set(m.domain, (domainMap.get(m.domain) ?? 0) + 1);
		if (m.comparabilidad === 'exacta') exacta += 1;
		else if (m.comparabilidad === 'homologada') homologada += 1;
		else if (m.comparabilidad === 'no_comparable') no_comparable += 1;
	}

	return {
		datasets,
		comparability: { exacta, homologada, no_comparable },
		domains: Array.from(domainMap.entries())
			.map(([domain, count]) => ({ domain, count }))
			.sort((a, b) => b.count - a.count)
	};
}
