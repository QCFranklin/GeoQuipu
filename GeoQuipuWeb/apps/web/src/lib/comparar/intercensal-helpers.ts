import type { AnalysisProvenance, GeoLevel } from '$lib/api/types';
import type { BarDatum } from '$lib/components/charts/UPlotChart.svelte';
import type { MapFeatureDatum } from '$lib/components/map/map-labels';
import type { GeoTableRow } from '$lib/components/table/GeoTable.svelte';
import { matchesGeoScope } from '$lib/explorador/explorer-helpers';
import { formatDecimal, formatIneiCount, formatPercent } from '$lib/format';
import type { AggregateParquetRow } from '$lib/mosaic/coordinator';
import type { CrosswalkMode } from '$lib/state/url-state.svelte';

export interface ComparedItem {
	geo_id: string;
	profileGeoId: string;
	nombre: string;
	valueA: number | null;
	valueB: number | null;
	deltaAbs: number | null;
	deltaDisplay: number | null;
	cagrPct: number | null;
	nObs: number | null;
	suppressed: boolean;
	flags: string[];
}

export interface CompareSummaryStats {
	count: number;
	validCount: number;
	labelA: string;
	labelB: string;
	summaryA: string;
	summaryB: string;
	medianDelta: string;
	medianCagr: string | null;
	topGain: ComparedItem | null;
	topDecline: ComparedItem | null;
}

export function canonicalTerritoryGeoId(geoId: string): string {
	if (geoId.startsWith('harm:')) {
		const code = geoId.split(':').at(-1);
		if (code && code.length === 6) return `dist:${code}`;
		if (code && code.length === 4) return `prov:${code}`;
		if (code && code.length === 2) return `dpto:${code}`;
	}
	return geoId;
}

export function buildTerritoryNameLookup(
	rowsA: ReadonlyArray<AggregateParquetRow>,
	rowsB: ReadonlyArray<AggregateParquetRow>
): Map<string, string> {
	const map = new Map<string, string>();
	for (const r of [...rowsA, ...rowsB]) {
		if (!r.geo_id || !r.nombre) continue;
		map.set(r.geo_id, r.nombre);
		if (r.geo_id.startsWith('dist:')) {
			const code = r.geo_id.slice(5);
			map.set(`harm:2017_2025:${code}`, r.nombre);
		}
	}
	return map;
}

function extractOfficialValue(row: AggregateParquetRow, metricId: string): number | null {
	if (metricId === 'agg_hogares') return row.hogares;
	if (metricId === 'agg_viviendas_empadronadas') return row.viviendas_empadronadas;
	if (metricId === 'agg_hogares_sobre_pob') {
		return row.pob_censada && row.pob_censada > 0 && row.hogares !== null
			? row.hogares / row.pob_censada
			: null;
	}
	return row.pob_censada;
}

function consolidateLima2025(rowsB: ReadonlyArray<AggregateParquetRow>): AggregateParquetRow[] {
	const hasLima15 = rowsB.some((r) => r.geo_id === 'dpto:15');
	const limaReg = rowsB.find((r) => r.geo_id === 'dpto:26');
	const limaMet = rowsB.find((r) => r.geo_id === 'dpto:27');
	if (hasLima15 || (!limaReg && !limaMet)) return [...rowsB];

	const rest = rowsB.filter((r) => r.geo_id !== 'dpto:26' && r.geo_id !== 'dpto:27');
	const pob = (limaReg?.pob_censada ?? 0) + (limaMet?.pob_censada ?? 0);
	const hog = (limaReg?.hogares ?? 0) + (limaMet?.hogares ?? 0);
	const viv = (limaReg?.viviendas_empadronadas ?? 0) + (limaMet?.viviendas_empadronadas ?? 0);
	const base = (limaMet ?? limaReg)!;
	rest.push({
		...base,
		geo_id: 'dpto:15',
		geo_level: 'departamento',
		parent_geo_id: 'pais:PER',
		codigo: '15',
		nombre: 'Lima (unificado 2017↔2025)',
		pob_censada: pob,
		hogares: hog,
		viviendas_empadronadas: viv
	});
	return rest;
}

export function buildComparedRows(params: {
	isBlockedNoComparable: boolean;
	isOfficialSeries: boolean;
	metricId: string;
	geoLevel: GeoLevel;
	harmonizationMode: CrosswalkMode;
	reversedDirection: boolean;
	datasetA: string;
	datasetB: string;
	scopeGeoId: string | null;
	displayMultiplier: number;
	territoryNameMap: ReadonlyMap<string, string>;
	officialData: { rowsA: AggregateParquetRow[]; rowsB: AggregateParquetRow[] } | null;
	intercensalRows: Array<Record<string, unknown>> | null;
}): ComparedItem[] {
	const {
		isBlockedNoComparable,
		isOfficialSeries,
		metricId,
		geoLevel,
		harmonizationMode,
		reversedDirection,
		datasetA,
		datasetB,
		scopeGeoId,
		displayMultiplier,
		territoryNameMap,
		officialData,
		intercensalRows
	} = params;

	if (isBlockedNoComparable) return [];

	if (isOfficialSeries && officialData) {
		const rawRowsB =
			geoLevel === 'departamento' && harmonizationMode === 'fronteras_constantes'
				? consolidateLima2025(officialData.rowsB)
				: officialData.rowsB;

		const scopeA = translateScopeForDataset(scopeGeoId, datasetA);
		const scopeB = translateScopeForDataset(scopeGeoId, datasetB);
		const mapA = new Map<string, AggregateParquetRow>();
		const mapB = new Map<string, AggregateParquetRow>();
		for (const r of officialData.rowsA) {
			if (matchesGeoScope(r.geo_id, r.parent_geo_id, scopeA, geoLevel)) {
				mapA.set(normalizeLimaKeyForOfficialJoin(r.geo_id, datasetA), r);
			}
		}
		for (const r of rawRowsB) {
			if (matchesGeoScope(r.geo_id, r.parent_geo_id, scopeB, geoLevel)) {
				mapB.set(normalizeLimaKeyForOfficialJoin(r.geo_id, datasetB), r);
			}
		}

		const allKeys = Array.from(new Set([...mapA.keys(), ...mapB.keys()])).sort();
		const years = Math.abs(
			(datasetB === 'censo_2025' ? 2025.8 : 2017.8) - (datasetA === 'censo_2017' ? 2017.8 : 2025.8)
		);
		const items: ComparedItem[] = [];
		for (const joinKey of allKeys) {
			const ra = mapA.get(joinKey) ?? null;
			const rb = mapB.get(joinKey) ?? null;
			const baseA = ra ? extractOfficialValue(ra, metricId) : null;
			const baseB = rb ? extractOfficialValue(rb, metricId) : null;
			const va = reversedDirection ? baseB : baseA;
			const vb = reversedDirection ? baseA : baseB;
			const deltaAbs = va !== null && vb !== null ? vb - va : null;
			const deltaPct = va !== null && va > 0 && vb !== null ? ((vb - va) / va) * 100 : null;
			const cagrPct =
				va !== null && va > 0 && vb !== null && vb > 0 && years > 0
					? (Math.pow(vb / va, 1 / years) - 1) * 100
					: null;
			const gid = rb?.geo_id ?? ra?.geo_id ?? joinKey;
			items.push({
				geo_id: gid,
				profileGeoId: gid,
				nombre: rb?.nombre ?? ra?.nombre ?? territoryNameMap.get(joinKey) ?? gid,
				valueA: va,
				valueB: vb,
				deltaAbs,
				deltaDisplay: deltaPct,
				cagrPct,
				nObs: (reversedDirection ? ra?.pob_censada : rb?.pob_censada) ?? rb?.pob_censada ?? ra?.pob_censada ?? null,
				suppressed: false,
				flags: !ra || !rb ? ['cambio_limite_o_creacion'] : []
			});
		}
		return items;
	}

	if (!isOfficialSeries && intercensalRows) {
		return intercensalRows
			.filter((r) => {
				if (!scopeGeoId || scopeGeoId === 'pais:PER') return true;
				const canonical = canonicalTerritoryGeoId(String(r.geo_id ?? ''));
				return matchesGeoScope(canonical, null, scopeGeoId, geoLevel);
			})
			.map((r) => {
				const gid = String(r.geo_id ?? '');
				const profId = canonicalTerritoryGeoId(gid);
				const baseA = typeof r.value_from === 'number' ? r.value_from * displayMultiplier : null;
				const baseB = typeof r.value_to === 'number' ? r.value_to * displayMultiplier : null;
				const va = reversedDirection ? baseB : baseA;
				const vb = reversedDirection ? baseA : baseB;
				const sign = reversedDirection ? -1 : 1;
				const dpp = typeof r.delta_pp === 'number' ? r.delta_pp * sign : null;
				const dabs = typeof r.delta_abs === 'number' ? r.delta_abs * displayMultiplier * sign : null;
				const cagr = typeof r.cagr === 'number' ? r.cagr * 100 * sign : null;
				const resolvedName =
					(typeof r.nombre === 'string' && r.nombre.trim() ? r.nombre : null) ??
					territoryNameMap.get(gid) ??
					territoryNameMap.get(profId) ??
					gid;
				return {
					geo_id: gid,
					profileGeoId: profId,
					nombre: resolvedName,
					valueA: va,
					valueB: vb,
					deltaAbs: dabs,
					deltaDisplay: dpp ?? dabs,
					cagrPct: cagr,
					nObs:
						typeof (reversedDirection ? r.den_from : r.den_to) === 'number'
							? Number(reversedDirection ? r.den_from : r.den_to)
							: null,
					suppressed: Boolean(r.suppressed),
					flags: Array.isArray(r.quality_flags) ? r.quality_flags.map(String) : []
				};
			});
	}

	return [];
}

export function buildCompareSummary(params: {
	comparedRows: ComparedItem[];
	isOfficialSeries: boolean;
	metricId: string;
	labelA: string;
	labelB: string;
}): CompareSummaryStats | null {
	const { comparedRows, isOfficialSeries, metricId, labelA, labelB } = params;
	if (comparedRows.length === 0) return null;
	const valid = comparedRows.filter(
		(r) => !r.suppressed && r.valueA !== null && r.valueB !== null && r.deltaDisplay !== null
	);
	if (valid.length === 0) return null;

	const isCountSeries = isOfficialSeries && metricId !== 'agg_hogares_sobre_pob';
	let summaryA = '—';
	let summaryB = '—';
	if (isCountSeries) {
		const totA = valid.reduce((acc, r) => acc + (r.valueA ?? 0), 0);
		const totB = valid.reduce((acc, r) => acc + (r.valueB ?? 0), 0);
		summaryA = formatIneiCount(Math.round(totA));
		summaryB = formatIneiCount(Math.round(totB));
	} else {
		const avgA = valid.reduce((acc, r) => acc + (r.valueA ?? 0), 0) / valid.length;
		const avgB = valid.reduce((acc, r) => acc + (r.valueB ?? 0), 0) / valid.length;
		summaryA = isOfficialSeries ? formatDecimal(avgA, 3) : formatPercent(avgA);
		summaryB = isOfficialSeries ? formatDecimal(avgB, 3) : formatPercent(avgB);
	}

	const sortedDeltas = valid.map((r) => r.deltaDisplay as number).sort((a, b) => a - b);
	const mid = Math.floor(sortedDeltas.length / 2);
	const med =
		sortedDeltas.length % 2 === 1
			? sortedDeltas[mid]
			: (sortedDeltas[mid - 1] + sortedDeltas[mid]) / 2;
	const sign = med > 0 ? '+' : '';
	const medianDelta = `${sign}${formatDecimal(med, 1)}${isOfficialSeries ? '%' : ' p.p.'}`;

	const sortedCagr = valid
		.map((r) => r.cagrPct)
		.filter((v): v is number => v !== null && Number.isFinite(v))
		.sort((a, b) => a - b);
	let medianCagr: string | null = null;
	if (sortedCagr.length > 0) {
		const cm = Math.floor(sortedCagr.length / 2);
		const mc =
			sortedCagr.length % 2 === 1 ? sortedCagr[cm] : (sortedCagr[cm - 1] + sortedCagr[cm]) / 2;
		medianCagr = `${mc > 0 ? '+' : ''}${formatDecimal(mc, 2)}%/año`;
	}

	const byGain = [...valid].sort((a, b) => (b.deltaDisplay ?? 0) - (a.deltaDisplay ?? 0));
	return {
		count: comparedRows.length,
		validCount: valid.length,
		labelA,
		labelB,
		summaryA,
		summaryB,
		medianDelta,
		medianCagr,
		topGain: byGain[0] ?? null,
		topDecline: byGain[byGain.length - 1] ?? null
	};
}

export function buildCompareProvenance(params: {
	isOfficialSeries: boolean;
	arrowProvenance: AnalysisProvenance | null;
	comparedRows: ComparedItem[];
	datasetA: string;
	datasetB: string;
	metricId: string;
	geoLevel: GeoLevel;
	scopeGeoId: string | null;
	harmonizationMode: CrosswalkMode;
}): AnalysisProvenance | null {
	const {
		isOfficialSeries,
		arrowProvenance,
		comparedRows,
		datasetA,
		datasetB,
		metricId,
		geoLevel,
		scopeGeoId,
		harmonizationMode
	} = params;
	if (!isOfficialSeries && arrowProvenance) return arrowProvenance;
	if (isOfficialSeries && comparedRows.length > 0) {
		return {
			release_id: 'dr-dev-r0',
			catalog_version: '1.0.0',
			dataset_id: datasetA,
			comparison_dataset_id: datasetB,
			metric_id: metricId,
			metric_version: 1,
			geo_level: geoLevel,
			territory_scope: scopeGeoId ?? 'nacional',
			source_table: `agregados_${geoLevel}`,
			n_units: comparedRows.length,
			n_units_suppressed: 0,
			n_observations_valid: comparedRows.filter((r) => r.deltaDisplay !== null).length,
			n_excluded_or_missing: comparedRows.filter((r) => r.deltaDisplay === null).length,
			statistical_methods: ['comparativo_intercensal_parquet', 'cagr'],
			warnings: [
				harmonizationMode === 'fronteras_constantes' && geoLevel === 'departamento'
					? 'Lima consolidada entre censos (`dpto:26` + `dpto:27` → `dpto:15`) para mantener fronteras departamentales constantes.'
					: harmonizationMode === 'fronteras_constantes'
						? 'Comparación en límites homogéneos emparejados por código UBIGEO INEI.'
						: 'Reasignación territorial a límites del operativo destino.'
			],
			citation: 'INEI — Censos Nacionales 2017 y 2025 (series oficiales agregadas)',
			execution_ms: 0
		};
	}
	return null;
}

export function toCompareMapRecords(
	comparedRows: ComparedItem[],
	field: 'valueA' | 'valueB' | 'deltaDisplay'
): MapFeatureDatum[] {
	const records = comparedRows.map((r) => ({
		geo_id: r.geo_id,
		nombre: r.nombre,
		value: r[field],
		n: r.nObs,
		suppressed: r.suppressed
	}));
	const lima15 = records.find((r) => r.geo_id === 'dpto:15');
	if (lima15) {
		if (!records.some((r) => r.geo_id === 'dpto:26')) {
			records.push({ ...lima15, geo_id: 'dpto:26', nombre: 'Región Lima (ref. dpto:15)' });
		}
		if (!records.some((r) => r.geo_id === 'dpto:27')) {
			records.push({ ...lima15, geo_id: 'dpto:27', nombre: 'Lima Metropolitana (ref. dpto:15)' });
		}
	}
	const existingIds = new Set(records.map((r) => r.geo_id));
	for (const rec of [...records]) {
		const alt17 = translateScopeForDataset(rec.geo_id, 'censo_2017');
		if (alt17 && !existingIds.has(alt17)) {
			existingIds.add(alt17);
			records.push({ ...rec, geo_id: alt17 });
		}
		const alt25 = translateScopeForDataset(rec.geo_id, 'censo_2025');
		if (alt25 && !existingIds.has(alt25)) {
			existingIds.add(alt25);
			records.push({ ...rec, geo_id: alt25 });
		}
	}
	return records;
}

export function buildCompareBarData(comparedRows: ComparedItem[]): BarDatum[] {
	return comparedRows
		.filter((r) => r.deltaDisplay !== null)
		.sort((a, b) => Math.abs(b.deltaDisplay ?? 0) - Math.abs(a.deltaDisplay ?? 0))
		.slice(0, 16)
		.map((r) => ({
			label: r.nombre,
			value: r.deltaDisplay ?? 0,
			geoIds: [r.geo_id]
		}));
}

export function buildCompareTableRows(
	comparedRows: ComparedItem[],
	opts: { isOfficialSeries: boolean; metricId: string; labelA: string; labelB: string }
): GeoTableRow[] {
	const { isOfficialSeries, metricId, labelA, labelB } = opts;
	const fmtVal = (v: number | null): string => {
		if (v === null) return '—';
		if (metricId === 'agg_hogares_sobre_pob') return formatDecimal(v, 3);
		if (isOfficialSeries) return formatIneiCount(Math.round(v));
		return formatPercent(v);
	};
	return comparedRows.map((r) => ({
		geo_id: r.geo_id,
		profileGeoId: r.profileGeoId,
		codigo: r.profileGeoId.split(':').at(-1) ?? r.geo_id,
		nombre: r.nombre,
		value: r.deltaDisplay,
		n: r.nObs,
		suppressed: r.suppressed,
		lowReliability: r.flags.includes('low_reliability'),
		subtitle: `${labelA}: ${fmtVal(r.valueA)} → ${labelB}: ${fmtVal(r.valueB)}`
	}));
}

export function resolveComparePmtiles(params: {
	isOfficialSeries: boolean;
	geoLevel: GeoLevel;
	harmonizationMode: CrosswalkMode;
	datasetA: string;
	datasetB: string;
	leftDatasetId: string;
	rightDatasetId: string;
}): { useHarmPmtiles: boolean; pmtilesA: string; pmtilesB: string; pmtilesDelta: string } {
	const { isOfficialSeries, geoLevel, harmonizationMode, datasetA, datasetB, leftDatasetId, rightDatasetId } = params;
	const useHarmPmtiles =
		!isOfficialSeries && geoLevel === 'distrito' && harmonizationMode === 'fronteras_constantes';
	return {
		useHarmPmtiles,
		pmtilesA: useHarmPmtiles ? 'harm_2017_2025.pmtiles' : `${leftDatasetId}.pmtiles`,
		pmtilesB: useHarmPmtiles ? 'harm_2017_2025.pmtiles' : `${rightDatasetId}.pmtiles`,
		pmtilesDelta: useHarmPmtiles
			? 'harm_2017_2025.pmtiles'
			: isOfficialSeries && geoLevel === 'departamento' && harmonizationMode === 'fronteras_constantes'
				? `${datasetA}.pmtiles`
				: `${datasetB}.pmtiles`
	};
}

export function translateScopeForDataset(scopeGeoId: string | null, datasetId: string): string | null {
	if (!scopeGeoId || scopeGeoId === 'pais:PER') return scopeGeoId;
	const [prefix, code] = scopeGeoId.split(':');
	if (!code) return scopeGeoId;
	if (datasetId === 'censo_2017') {
		if (prefix === 'dpto' && (code === '26' || code === '27')) return 'dpto:15';
		if (prefix === 'prov' && code === '2701') return 'prov:1501';
		if (prefix === 'prov' && code.startsWith('26')) return `prov:15${code.slice(2)}`;
		if (prefix === 'dist' && code.startsWith('2701')) return `dist:1501${code.slice(4)}`;
		if (prefix === 'dist' && code.startsWith('26')) return `dist:15${code.slice(2)}`;
	}
	if (datasetId === 'censo_2025') {
		if (prefix === 'dpto' && code === '15') return 'dpto:27';
		if (prefix === 'prov' && code === '1501') return 'prov:2701';
		if (prefix === 'prov' && code.startsWith('15')) return `prov:26${code.slice(2)}`;
		if (prefix === 'dist' && code.startsWith('1501')) return `dist:2701${code.slice(4)}`;
		if (prefix === 'dist' && code.startsWith('15')) return `dist:26${code.slice(2)}`;
	}
	return scopeGeoId;
}

function normalizeLimaKeyForOfficialJoin(geoId: string, datasetId: string): string {
	const [prefix, code] = geoId.split(':');
	if (!code || datasetId !== 'censo_2025') return geoId;
	if (prefix === 'prov' && code === '2701') return 'prov:1501';
	if (prefix === 'prov' && code.startsWith('26')) return `prov:15${code.slice(2)}`;
	if (prefix === 'dist' && code.startsWith('2701')) return `dist:1501${code.slice(4)}`;
	if (prefix === 'dist' && code.startsWith('26')) return `dist:15${code.slice(2)}`;
	return geoId;
}

export function resolveCompareScopePrefix(
	scopeGeoId: string | null,
	geoLevel: GeoLevel,
	useHarmPmtiles: boolean,
	datasetId = 'censo_2025'
): string | null {
	if (!scopeGeoId || scopeGeoId === 'pais:PER') return null;
	const normalized = useHarmPmtiles
		? translateScopeForDataset(scopeGeoId, 'censo_2017')
		: translateScopeForDataset(scopeGeoId, datasetId);
	if (!normalized) return null;
	const [prefix, code] = normalized.split(':');
	if (!code) return null;
	if (prefix === 'dpto' && geoLevel === 'distrito') {
		return useHarmPmtiles ? `harm:2017_2025:${code}` : `dist:${code}`;
	}
	if (prefix === 'dpto' && geoLevel === 'provincia') return `prov:${code}`;
	if (prefix === 'prov' && geoLevel === 'distrito') {
		return useHarmPmtiles ? `harm:2017_2025:${code}` : `dist:${code}`;
	}
	return null;
}
