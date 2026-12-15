import type {
	AnalysisProvenance,
	DatasetInfo,
	GeoLevel
} from '$lib/api/types';
import type { ChoroplethScale } from '$lib/color/scales';
import type { ScatterDatum } from '$lib/components/charts/scatter-axes';
import type { BarDatum } from '$lib/components/charts/UPlotChart.svelte';
import type { GeoTableRow } from '$lib/components/table/GeoTable.svelte';
import { formatDecimal, formatMetricValue } from '$lib/format';
import type { AggregateParquetRow } from '$lib/mosaic/coordinator';

export const FALLBACK_DATASETS: DatasetInfo[] = [
	{
		dataset_id: 'censo_2017',
		version: '2017.1',
		nombre: 'Censo Nacional 2017',
		nombre_corto: 'Censo 2017',
		fecha_referencia: '2017-10-22',
		anio: 2017,
		operativo: 'censo_poblacion_vivienda',
		fuente_institucion: 'INEI',
		universo: '',
		microdata_status: 'complete',
		niveles_geograficos: ['pais', 'departamento', 'provincia', 'distrito'],
		citacion: ''
	},
	{
		dataset_id: 'censo_2025',
		version: '2025.1',
		nombre: 'Censo Nacional 2025',
		nombre_corto: 'Censo 2025',
		fecha_referencia: '2025-09-15',
		anio: 2025,
		operativo: 'censo_poblacion_vivienda',
		fuente_institucion: 'INEI',
		universo: '',
		microdata_status: 'complete',
		niveles_geograficos: ['pais', 'departamento', 'provincia', 'distrito'],
		citacion: ''
	}
];

export interface ExplorerKpiSummary {
	count: number;
	suppressedCount: number;
	lowRelCount: number;
	aggregateLabel: string;
	aggregateValue: string;
	highest: GeoTableRow;
	lowest: GeoTableRow;
}

export function extractScopeBbox(raw: unknown): readonly [number, number, number, number] | null {
	if (!Array.isArray(raw) || raw.length !== 4) return null;
	const nums = raw.map(Number);
	if (nums.some((n) => !Number.isFinite(n))) return null;
	return [nums[0], nums[1], nums[2], nums[3]];
}

export function matchesGeoScope(
	rowGeoId: string,
	rowParentGeoId: string | null,
	scopeId: string | null,
	targetLevel: GeoLevel
): boolean {
	if (!scopeId || scopeId === 'pais:PER') return true;
	const [scopePrefix, scopeCode] = scopeId.split(':');
	if (!scopeCode) return rowGeoId === scopeId;
	if (scopePrefix === 'dpto') {
		if (targetLevel === 'departamento') return rowGeoId === scopeId;
		if (targetLevel === 'provincia') return rowGeoId.startsWith(`prov:${scopeCode}`);
		if (targetLevel === 'distrito') return rowGeoId.startsWith(`dist:${scopeCode}`);
	}
	if (scopePrefix === 'prov') {
		if (targetLevel === 'provincia') return rowGeoId === scopeId;
		if (targetLevel === 'distrito') return rowGeoId.startsWith(`dist:${scopeCode}`);
		if (targetLevel === 'departamento') return rowGeoId === `dpto:${scopeCode.slice(0, 2)}`;
	}
	if (scopePrefix === 'dist') {
		return rowGeoId === scopeId || rowParentGeoId === scopeId;
	}
	return rowGeoId === scopeId || rowParentGeoId === scopeId;
}

export function scaleConfidenceBound(bound: unknown, unit: string): number | null {
	if (typeof bound !== 'number' || !Number.isFinite(bound)) return null;
	if (unit === 'percent' && bound >= 0 && bound <= 1) return bound * 100;
	return bound;
}

export function resolveExplorerUnit(metricId: string, metaUnit?: string): string {
	if (metricId === 'agg_hogares_sobre_pob') return 'ratio';
	if (metricId.startsWith('agg_')) return 'count';
	return metaUnit ?? 'percent';
}

export function resolveExplorerTitle(metricId: string, metaNombre?: string): string {
	if (metricId === 'agg_pob_censada') return 'Población censada oficial (INEI)';
	if (metricId === 'agg_hogares') return 'Total de hogares censados (INEI)';
	if (metricId === 'agg_viviendas_empadronadas') return 'Viviendas empadronadas (INEI)';
	if (metricId === 'agg_hogares_sobre_pob') return 'Razón hogares / población (Wilson IC 95%)';
	return metaNombre ?? metricId;
}

export function buildExplorerRows(params: {
	metricId: string;
	activeUnit: string;
	classicRows: Array<Record<string, unknown>> | null;
	indicatorRows: Array<Record<string, unknown>> | null;
	mosaicFiltered: AggregateParquetRow[];
	mosaicAll: AggregateParquetRow[];
}): GeoTableRow[] {
	const {
		metricId,
		activeUnit,
		classicRows,
		indicatorRows,
		mosaicFiltered,
		mosaicAll
	} = params;

	if (metricId === 'agg_hogares_sobre_pob') {
		if (!classicRows) return [];
		const nameLookup = new Map(mosaicAll.map((r) => [r.geo_id, r]));
		return classicRows.map((row) => {
			const gid = String(row.geo_id ?? '');
			const meta = nameLookup.get(gid);
			const val =
				typeof row.estimate === 'number'
					? row.estimate
					: typeof row.value === 'number'
						? row.value
						: typeof row.prop === 'number'
							? row.prop
							: null;
			const flags = Array.isArray(row.quality_flags) ? row.quality_flags.map(String) : [];
			return {
				geo_id: gid,
				codigo: meta?.codigo ?? gid.split(':')[1] ?? gid,
				nombre: String(row.nombre ?? meta?.nombre ?? gid),
				value: val,
				ci_low: typeof row.ci_low === 'number' ? row.ci_low : null,
				ci_high: typeof row.ci_high === 'number' ? row.ci_high : null,
				n: typeof row.den === 'number' ? row.den : (meta?.pob_censada ?? null),
				suppressed: Boolean(row.suppressed),
				lowReliability: Boolean(row.low_reliability) || flags.includes('low_reliability')
			};
		});
	}

	if (!metricId.startsWith('agg_')) {
		if (!indicatorRows) return [];
		return indicatorRows.map((row) => {
			const gid = String(row.geo_id ?? '');
			const flags = Array.isArray(row.quality_flags) ? row.quality_flags.map(String) : [];
			return {
				geo_id: gid,
				codigo: gid.split(':')[1] ?? gid,
				nombre: String(row.nombre ?? gid),
				value:
					typeof row.display_value === 'number'
						? row.display_value
						: typeof row.value === 'number'
							? row.value
							: null,
				ci_low: scaleConfidenceBound(row.ci_low, activeUnit),
				ci_high: scaleConfidenceBound(row.ci_high, activeUnit),
				n: typeof row.den === 'number' ? row.den : null,
				suppressed: Boolean(row.suppressed),
				lowReliability: flags.includes('low_reliability')
			};
		});
	}

	const fieldKey: 'pob_censada' | 'hogares' | 'viviendas_empadronadas' =
		metricId === 'agg_hogares'
			? 'hogares'
			: metricId === 'agg_viviendas_empadronadas'
				? 'viviendas_empadronadas'
				: 'pob_censada';

	return mosaicFiltered.map((r) => ({
		geo_id: r.geo_id,
		codigo: r.codigo,
		nombre: r.nombre,
		value: r[fieldKey],
		n: r.pob_censada,
		suppressed: false,
		lowReliability: false
	}));
}

export function buildExplorerProvenance(params: {
	metricId: string;
	datasetId: string;
	mapGeoLevel: GeoLevel;
	scopeGeoId: string | null;
	classicProvenance: AnalysisProvenance | null;
	indicatorProvenance: AnalysisProvenance | null;
	mosaicCount: number;
}): AnalysisProvenance | null {
	const {
		metricId,
		datasetId,
		mapGeoLevel,
		scopeGeoId,
		classicProvenance,
		indicatorProvenance,
		mosaicCount
	} = params;
	if (metricId === 'agg_hogares_sobre_pob' && classicProvenance) return classicProvenance;
	if (!metricId.startsWith('agg_') && indicatorProvenance) return indicatorProvenance;
	if (mosaicCount > 0) {
		return {
			release_id: 'dr-dev-r0',
			catalog_version: '1.0.0',
			dataset_id: datasetId,
			metric_id: metricId,
			metric_version: 1,
			geo_level: mapGeoLevel,
			territory_scope: scopeGeoId ?? 'nacional',
			source_table: `${datasetId}_agregados_${mapGeoLevel}.parquet (DuckDB-Wasm / Mosaic)`,
			n_units: mosaicCount,
			n_units_suppressed: 0,
			n_observations_valid: mosaicCount,
			n_excluded_or_missing: 0,
			statistical_methods: ['agregación oficial INEI'],
			warnings: [],
			citation: `INEI (${datasetId === 'censo_2025' ? '2025' : '2018'}). Resultados oficiales agregados a nivel ${mapGeoLevel}.`,
			execution_ms: 0
		};
	}
	return null;
}

export function buildExplorerKpiSummary(
	unifiedRows: GeoTableRow[],
	activeUnit: string
): ExplorerKpiSummary | null {
	const valid = unifiedRows
		.filter((r) => !r.suppressed && typeof r.value === 'number' && Number.isFinite(r.value))
		.sort((a, b) => (b.value ?? 0) - (a.value ?? 0));
	if (valid.length === 0) return null;
	const suppressedCount = unifiedRows.filter((r) => r.suppressed).length;
	const lowRelCount = unifiedRows.filter((r) => r.lowReliability).length;
	const totalOrAvg =
		activeUnit === 'count'
			? valid.reduce((acc, r) => acc + (r.value ?? 0), 0)
			: valid.reduce((acc, r) => acc + (r.value ?? 0), 0) / valid.length;

	return {
		count: unifiedRows.length,
		suppressedCount,
		lowRelCount,
		aggregateLabel: activeUnit === 'count' ? 'Total acumulado' : 'Promedio simple del ámbito',
		aggregateValue: formatMetricValue(totalOrAvg, activeUnit),
		highest: valid[0],
		lowest: valid[valid.length - 1]
	};
}

export function buildHistogramBars(
	unifiedRows: GeoTableRow[],
	activeScale: ChoroplethScale,
	activeUnit: string,
	chartRows: ReadonlyArray<{ label: string; value: number; geo_id?: string }> | null
): BarDatum[] {
	if (chartRows && chartRows.length > 0) {
		return chartRows.map((r) => ({
			label: r.label,
			value: r.value,
			geoIds: r.geo_id ? [r.geo_id] : undefined
		}));
	}
	if (activeScale.bins.length === 0) return [];
	return activeScale.bins.map((bin) => {
		const ids = unifiedRows
			.filter(
				(r) =>
					!r.suppressed &&
					r.value !== null &&
					r.value >= bin.min &&
					(r.value <= bin.max || bin.index === activeScale.bins.length - 1)
			)
			.map((r) => r.geo_id);
		return {
			label: `${formatDecimal(bin.min, activeUnit === 'ratio' ? 3 : 1)}–${formatDecimal(bin.max, activeUnit === 'ratio' ? 3 : 1)}`,
			value: bin.count,
			geoIds: ids
		};
	});
}

export function buildScatterPoints(
	unifiedRows: GeoTableRow[],
	mosaicFiltered: AggregateParquetRow[],
	metricId: string,
	selectedGeoIds: ReadonlyArray<string>
): ScatterDatum[] {
	if (unifiedRows.length === 0 || mosaicFiltered.length === 0) return [];
	const mosaicByGeo = new Map(mosaicFiltered.map((r) => [r.geo_id, r]));
	const selectedSet = new Set(selectedGeoIds);
	const pts: ScatterDatum[] = [];
	for (const row of unifiedRows) {
		if (row.suppressed || row.value === null) continue;
		const m = mosaicByGeo.get(row.geo_id);
		const pop = m?.pob_censada ?? row.n ?? 0;
		const yVal = metricId === 'agg_pob_censada' ? (m?.hogares ?? row.value) : row.value;
		if (pop > 0 && yVal !== null && Number.isFinite(yVal)) {
			pts.push({
				geo_id: row.geo_id,
				label: row.nombre,
				x: Math.log10(Math.max(1, pop)),
				y: yVal,
				category: selectedSet.has(row.geo_id) ? 1 : 0
			});
		}
	}
	return pts;
}

export function formatNationalBannerValue(params: {
	geoLevel: GeoLevel;
	metricId: string;
	activeUnit: string;
	indicatorRow?: Record<string, unknown> | null;
	nationalMosaicRow?: AggregateParquetRow | null;
}): string | null {
	const { geoLevel, metricId, activeUnit, indicatorRow, nationalMosaicRow } = params;
	if (geoLevel !== 'pais') return null;
	if (!metricId.startsWith('agg_')) {
		if (!indicatorRow) return null;
		const v =
			typeof indicatorRow.display_value === 'number'
				? indicatorRow.display_value
				: typeof indicatorRow.value === 'number'
					? indicatorRow.value
					: null;
		return v !== null ? formatMetricValue(v, activeUnit) : null;
	}
	if (metricId === 'agg_hogares_sobre_pob' || !nationalMosaicRow) return null;
	const val =
		metricId === 'agg_hogares'
			? nationalMosaicRow.hogares
			: metricId === 'agg_viviendas_empadronadas'
				? nationalMosaicRow.viviendas_empadronadas
				: nationalMosaicRow.pob_censada;
	return val !== null ? formatMetricValue(val, 'count') : null;
}
