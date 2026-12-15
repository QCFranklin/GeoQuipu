import type { LisaClusterCode } from '$lib/color/scales';
import type { ScatterDatum } from '$lib/components/charts/scatter-axes';
import type { MapFeatureDatum } from '$lib/components/map/map-labels';
import type { GeoTableRow } from '$lib/components/table/GeoTable.svelte';
import { formatDecimal } from '$lib/format';

export type AggFieldOption =
	| 'pob_censada'
	| 'hogares'
	| 'viviendas_empadronadas'
	| 'hogares_sobre_pob'
	| 'viviendas_sobre_pob';

export type LabLayerMode = 'spatial' | 'classic';
export type LabScatterMode = 'moran' | 'eb_shrinkage';

export function resolveAggField(id: string): AggFieldOption | null {
	if (id === 'agg_pob_censada') return 'pob_censada';
	if (id === 'agg_hogares') return 'hogares';
	if (id === 'agg_viviendas_empadronadas') return 'viviendas_empadronadas';
	if (id === 'agg_hogares_sobre_pob') return 'hogares_sobre_pob';
	return null;
}

export function resolveClassicAggRatio(id: string): 'hogares_sobre_pob' | 'viviendas_sobre_pob' | null {
	if (id === 'agg_viviendas_empadronadas') return 'viviendas_sobre_pob';
	if (id.startsWith('agg_')) return 'hogares_sobre_pob';
	return null;
}

export function resolveLabUnit(metricId: string, metaUnit?: string): string {
	if (metricId === 'agg_hogares_sobre_pob') return 'ratio';
	if (metricId.startsWith('agg_')) return 'count';
	return metaUnit ?? 'percent';
}

export function scaleStatValue(
	value: unknown,
	unit: string,
	isOfficialCount: boolean
): number | null {
	if (typeof value !== 'number' || !Number.isFinite(value)) return null;
	if (!isOfficialCount && unit === 'percent' && value >= 0 && value <= 1) {
		return value * 100;
	}
	return value;
}

export function normalizeLisaCode(raw: unknown): LisaClusterCode {
	const txt = String(raw ?? 'NS').toUpperCase();
	if (txt === 'HH' || txt === 'LL' || txt === 'HL' || txt === 'LH') return txt;
	return 'NS';
}

export function extractClassicValue(row: Record<string, unknown>, classicOp: 'wilson_ci' | 'empirical_bayes'): number | null {
	if (classicOp === 'empirical_bayes' && typeof row.eb_rate === 'number') return row.eb_rate;
	if (typeof row.estimate === 'number') return row.estimate;
	if (typeof row.eb_rate === 'number') return row.eb_rate;
	if (typeof row.raw_rate === 'number') return row.raw_rate;
	if (typeof row.value === 'number') return row.value;
	return null;
}

export function isRowLowReliability(row: Record<string, unknown>): boolean {
	if (row.low_reliability === true) return true;
	if (Array.isArray(row.quality_flags)) {
		return row.quality_flags.map(String).includes('low_reliability');
	}
	return false;
}

export function buildLisaClusterCounts(
	spatialOp: 'moran_global' | 'lisa_local',
	spatialRows: Array<Record<string, unknown>>
): Record<LisaClusterCode, number> {
	const counts: Record<LisaClusterCode, number> = { HH: 0, LL: 0, HL: 0, LH: 0, NS: 0 };
	if (spatialOp !== 'lisa_local') return counts;
	for (const r of spatialRows) {
		counts[normalizeLisaCode(r.cluster_label)] += 1;
	}
	return counts;
}

export function buildLabMapRecords(params: {
	layerMode: LabLayerMode;
	spatialOp: 'moran_global' | 'lisa_local';
	classicOp: 'wilson_ci' | 'empirical_bayes';
	spatialRows: Array<Record<string, unknown>>;
	classicRows: Array<Record<string, unknown>>;
	unit: string;
	classicUnit: string;
	isOfficialCount: boolean;
}): MapFeatureDatum[] {
	const { layerMode, spatialOp, classicOp, spatialRows, classicRows, unit, classicUnit, isOfficialCount } =
		params;

	const classicByGeo = new Map<string, Record<string, unknown>>();
	for (const r of classicRows) classicByGeo.set(String(r.geo_id ?? ''), r);

	if (layerMode === 'spatial' && spatialRows.length > 0) {
		return spatialRows.map((r) => {
			const gid = String(r.geo_id ?? '');
			const cl = classicByGeo.get(gid);
			return {
				geo_id: gid,
				nombre: r.nombre ? String(r.nombre) : gid,
				value: scaleStatValue(r.value, unit, isOfficialCount),
				ci_low: cl ? scaleStatValue(cl.ci_low, classicUnit, false) : null,
				ci_high: cl ? scaleStatValue(cl.ci_high, classicUnit, false) : null,
				n: cl && typeof cl.den === 'number' ? cl.den : null,
				suppressed: Boolean(r.suppressed || cl?.suppressed),
				lowReliability: cl ? isRowLowReliability(cl) : false,
				lisa_cluster: spatialOp === 'lisa_local' ? normalizeLisaCode(r.cluster_label) : null
			};
		});
	}

	return classicRows.map((r) => ({
		geo_id: String(r.geo_id ?? ''),
		nombre: r.nombre ? String(r.nombre) : String(r.geo_id ?? ''),
		value: scaleStatValue(extractClassicValue(r, classicOp), classicUnit, false),
		ci_low: scaleStatValue(r.ci_low, classicUnit, false),
		ci_high: scaleStatValue(r.ci_high, classicUnit, false),
		n: typeof r.den === 'number' ? r.den : null,
		suppressed: Boolean(r.suppressed),
		lowReliability: isRowLowReliability(r)
	}));
}

export function buildMoranScatterPoints(
	spatialOp: 'moran_global' | 'lisa_local',
	spatialRows: Array<Record<string, unknown>>
): ScatterDatum[] {
	return spatialRows
		.filter((r) => typeof r.z === 'number' && typeof r.wz === 'number')
		.map((r) => {
			const code = spatialOp === 'lisa_local' ? normalizeLisaCode(r.cluster_label) : null;
			const cat =
				code === 'HH'
					? 1
					: code === 'LL'
						? 2
						: code === 'HL'
							? 3
							: code === 'LH'
								? 4
								: code === 'NS'
									? 0
									: Number(r.quadrant ?? 0);
			return {
				geo_id: String(r.geo_id ?? ''),
				label: r.nombre ? String(r.nombre) : String(r.geo_id ?? ''),
				x: Number(r.z),
				y: Number(r.wz),
				category: cat,
				categoryLabel: code ?? `Q${r.quadrant ?? 0}`
			};
		});
}

export function buildClassicShrinkagePoints(
	classicRows: Array<Record<string, unknown>>,
	classicUnit: string
): ScatterDatum[] {
	const pts: ScatterDatum[] = [];
	for (const r of classicRows) {
		if (r.suppressed) continue;
		const rawVal = scaleStatValue(r.raw_rate ?? r.estimate, classicUnit, false);
		const ebVal = scaleStatValue(r.eb_rate, classicUnit, false);
		if (rawVal === null || ebVal === null) continue;
		const lowRel = isRowLowReliability(r);
		pts.push({
			geo_id: String(r.geo_id ?? ''),
			label: r.nombre ? String(r.nombre) : String(r.geo_id ?? ''),
			x: rawVal,
			y: ebVal,
			category: lowRel ? 3 : 0,
			categoryLabel: lowRel ? 'n < 30 (mayor contracción)' : 'Confiable'
		});
	}
	return pts;
}

export function buildLabTableRows(params: {
	layerMode: LabLayerMode;
	spatialOp: 'moran_global' | 'lisa_local';
	classicOp: 'wilson_ci' | 'empirical_bayes';
	spatialRows: Array<Record<string, unknown>>;
	classicRows: Array<Record<string, unknown>>;
	unit: string;
	classicUnit: string;
	isOfficialCount: boolean;
}): GeoTableRow[] {
	const { layerMode, spatialOp, classicOp, spatialRows, classicRows, unit, classicUnit, isOfficialCount } =
		params;

	const classicByGeo = new Map<string, Record<string, unknown>>();
	for (const r of classicRows) classicByGeo.set(String(r.geo_id ?? ''), r);

	const spatialByGeo = new Map<string, Record<string, unknown>>();
	for (const r of spatialRows) spatialByGeo.set(String(r.geo_id ?? ''), r);

	if (layerMode === 'spatial' && spatialRows.length > 0) {
		return spatialRows.map((r) => {
			const gid = String(r.geo_id ?? '');
			const cl = classicByGeo.get(gid);
			const localI = typeof r.local_i === 'number' ? formatDecimal(r.local_i, 3) : null;
			const pFdr =
				typeof r.p_fdr === 'number'
					? r.p_fdr < 0.001
						? '<0.001'
						: formatDecimal(r.p_fdr, 3)
					: null;
			const zVal = typeof r.z === 'number' ? formatDecimal(r.z, 2) : null;
			const subtitle =
				spatialOp === 'lisa_local' && localI && pFdr
					? `I=${localI} · p_FDR=${pFdr}`
					: zVal
						? `z=${zVal} · Wz=${typeof r.wz === 'number' ? formatDecimal(r.wz, 2) : '—'}`
						: null;

			return {
				geo_id: gid,
				codigo: gid.split(':')[1] ?? gid,
				nombre: r.nombre ? String(r.nombre) : gid,
				value: scaleStatValue(r.value, unit, isOfficialCount),
				ci_low: cl ? scaleStatValue(cl.ci_low, classicUnit, false) : null,
				ci_high: cl ? scaleStatValue(cl.ci_high, classicUnit, false) : null,
				n: cl && typeof cl.den === 'number' ? cl.den : null,
				suppressed: Boolean(r.suppressed || cl?.suppressed),
				lowReliability: cl ? isRowLowReliability(cl) : false,
				lisa_cluster: spatialOp === 'lisa_local' && r.cluster_label ? String(r.cluster_label) : null,
				subtitle
			};
		});
	}

	return classicRows.map((r) => {
		const gid = String(r.geo_id ?? '');
		const sp = spatialByGeo.get(gid);
		const rawVal = scaleStatValue(r.raw_rate, classicUnit, false);
		const subtitle =
			classicOp === 'empirical_bayes' && rawVal !== null
				? `Tasa cruda: ${formatDecimal(rawVal, classicUnit === 'ratio' ? 3 : 1)}${classicUnit === 'percent' ? '%' : ''}`
				: null;
		return {
			geo_id: gid,
			codigo: gid.split(':')[1] ?? gid,
			nombre: r.nombre ? String(r.nombre) : gid,
			value: scaleStatValue(extractClassicValue(r, classicOp), classicUnit, false),
			ci_low: scaleStatValue(r.ci_low, classicUnit, false),
			ci_high: scaleStatValue(r.ci_high, classicUnit, false),
			n: typeof r.den === 'number' ? r.den : null,
			suppressed: Boolean(r.suppressed),
			lowReliability: isRowLowReliability(r),
			lisa_cluster: spatialOp === 'lisa_local' && sp?.cluster_label ? String(sp.cluster_label) : null,
			subtitle
		};
	});
}
