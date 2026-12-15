import type { ChoroplethScale } from '$lib/color/scales';
import type { MapFeatureDatum } from '$lib/components/map/map-labels';
import type { HomeMapSyncPatch, VisualSchemaResult } from '$lib/sse/quipubot-actions';
import { formatGeoLevelLabel, formatIneiCount, formatPercent, formatPpDelta } from '$lib/format';
import type { AggregateParquetRow } from '$lib/mosaic/coordinator';

export interface HomeDptoSnapshotRow {
	geo_id: string;
	codigo: string;
	nombre: string;
	lon: number | null;
	lat: number | null;
	pob_censada: number | null;
	hogares: number | null;
	viviendas_empadronadas: number | null;
}

export interface BuildHomeMapRecordsInput {
	hasActiveQuery: boolean;
	homeDataset: 'censo_2025' | 'censo_2017';
	homeMetric: string;
	homeLevel: string;
	homeUnit: string;
	homeTopicTitle: string;
	homeCompare: string | null;
	homeParentGeoId: string | null;
	homeFocusGeoId: string | null;
	homeIsolatedGeoId: string | null;
	homeFocusCenter: readonly [number, number] | null;
	homeFocusContext: HomeMapSyncPatch['focusContext'];
	homeLabelPoints: Record<string, readonly [number, number]> | null;
	botSchema: VisualSchemaResult | null;
	dptoRowsByDataset: {
		censo_2017: HomeDptoSnapshotRow[];
		censo_2025: HomeDptoSnapshotRow[];
	};
	nationalActiveTotalPop: number | null;
	compareRows: Array<Record<string, unknown>> | null;
	indicatorRows: Array<Record<string, unknown>> | null;
	mosaicRows: AggregateParquetRow[] | null;
}

export type HomeBottomSummary =
	| {
		mode: 'single';
		nombre: string;
		locationLabel: string;
		yearLabel: string;
		isOverview: boolean;
		rawValue: number | null;
		unit: string;
		num: number | null;
		den: number | null;
		missing: number | null;
		counts: HomeMapSyncPatch['territoryCounts'];
		valueFrom: number | null;
		valueTo: number | null;
	}
	| {
		mode: 'multi';
		count: number;
		levelLabel: string;
		highest: MapFeatureDatum;
		lowest: MapFeatureDatum;
		avg: number;
		unit: string;
		yearLabel: string;
	};

function resolvePointForGeo(
	gid: string,
	dptoInfo: { lon: number | null; lat: number | null } | undefined,
	homeLabelPoints: Record<string, readonly [number, number]> | null,
	homeFocusGeoId: string | null,
	homeFocusCenter: readonly [number, number] | null
): { lon: number | null; lat: number | null } {
	const fromMap = homeLabelPoints?.[gid];
	if (fromMap) return { lon: fromMap[0], lat: fromMap[1] };
	if (homeFocusGeoId === gid && homeFocusCenter) {
		return { lon: homeFocusCenter[0], lat: homeFocusCenter[1] };
	}
	if (dptoInfo?.lon != null && dptoInfo?.lat != null) {
		return { lon: dptoInfo.lon, lat: dptoInfo.lat };
	}
	return { lon: null, lat: null };
}

export function buildHomeMapRecords(input: BuildHomeMapRecordsInput): MapFeatureDatum[] {
	const {
		hasActiveQuery,
		homeDataset,
		homeMetric,
		homeLevel,
		homeUnit,
		homeTopicTitle,
		homeCompare,
		homeParentGeoId,
		homeFocusGeoId,
		homeIsolatedGeoId,
		homeFocusCenter,
		homeFocusContext,
		homeLabelPoints,
		botSchema,
		dptoRowsByDataset,
		nationalActiveTotalPop,
		compareRows,
		indicatorRows,
		mosaicRows
	} = input;

	if (!hasActiveQuery) {
		return dptoRowsByDataset.censo_2025.map((item) => ({
			geo_id: item.geo_id,
			nombre: item.nombre,
			lon: item.lon,
			lat: item.lat,
			value: null,
			subtitle: 'Pregunta abajo a QuipuBot sobre este territorio'
		}));
	}

	const dpto2017ByCode = new Map(dptoRowsByDataset.censo_2017.map((d) => [d.codigo, d]));
	const dptoActiveByGeoId = new Map(
		(homeDataset === 'censo_2017' ? dptoRowsByDataset.censo_2017 : dptoRowsByDataset.censo_2025).map(
			(d) => [d.geo_id, d]
		)
	);
	const yearLabel = homeDataset === 'censo_2025' ? '2025' : '2017';

	if (homeCompare && compareRows) {
		const filtered = homeIsolatedGeoId
			? compareRows.filter((r) => String(r.geo_id ?? '') === homeIsolatedGeoId)
			: compareRows;
		return filtered.map((row) => {
			const gid = String(row.geo_id ?? '');
			const pt = resolvePointForGeo(
				gid,
				dptoActiveByGeoId.get(gid),
				homeLabelPoints,
				homeFocusGeoId,
				homeFocusCenter
			);
			const rawDelta = typeof row.delta_pp === 'number' ? row.delta_pp : null;
			const vFrom = typeof row.value_from === 'number' ? row.value_from * 100 : null;
			const vTo = typeof row.value_to === 'number' ? row.value_to * 100 : null;
			const detailLines: Array<{ label: string; value: string }> = [];
			if (vFrom !== null) detailLines.push({ label: 'Censo 2017', value: formatPercent(vFrom) });
			if (vTo !== null) detailLines.push({ label: 'Censo 2025', value: formatPercent(vTo) });
			if (rawDelta !== null) detailLines.push({ label: 'Cambio neto', value: formatPpDelta(rawDelta) });
			return {
				geo_id: gid,
				nombre: String(row.nombre ?? gid),
				lon: pt.lon,
				lat: pt.lat,
				value: rawDelta,
				n: typeof row.den_to === 'number' ? row.den_to : null,
				suppressed: Boolean(row.suppressed),
				lowReliability: false,
				subtitle: `${homeTopicTitle} · Evolución 2017 → 2025`,
				detailLines
			};
		});
	}

	if (indicatorRows && (homeLevel !== 'departamento' || !homeMetric.startsWith('agg_'))) {
		const isPercent = homeUnit === 'percent';
		let totalNum = 0;
		let totalDen = 0;
		for (const r of indicatorRows) {
			if (!r.suppressed && typeof r.num === 'number' && typeof r.den === 'number') {
				totalNum += r.num;
				totalDen += r.den;
			}
		}
		const scopeAvg = isPercent && totalDen > 0 ? (totalNum / totalDen) * 100 : null;
		const visibleRows = homeIsolatedGeoId
			? indicatorRows.filter((r) => String(r.geo_id ?? '') === homeIsolatedGeoId)
			: indicatorRows;

		return visibleRows.map((row) => {
			const gid = String(row.geo_id ?? '');
			const dptoInfo = dptoActiveByGeoId.get(gid);
			const pt = resolvePointForGeo(
				gid,
				dptoInfo,
				homeLabelPoints,
				homeFocusGeoId,
				homeFocusCenter
			);
			const rawVal =
				typeof row.display_value === 'number'
					? row.display_value
					: typeof row.value === 'number'
						? isPercent && row.value <= 1
							? row.value * 100
							: row.value
						: null;
			const numVal = typeof row.num === 'number' ? row.num : null;
			const denVal = typeof row.den === 'number' ? row.den : null;
			const detailLines: Array<{ label: string; value: string }> = [];
			if (isPercent) {
				if (numVal !== null) {
					detailLines.push({ label: 'Con cobertura', value: formatIneiCount(Math.round(numVal)) });
				}
				if (denVal !== null) {
					detailLines.push({ label: 'Total evaluado', value: formatIneiCount(Math.round(denVal)) });
				}
				if (rawVal !== null && scopeAvg !== null && visibleRows.length > 1) {
					detailLines.push({ label: 'Vs. promedio visible', value: formatPpDelta(rawVal - scopeAvg) });
				}
			} else if (rawVal !== null && homeMetric === 'agg_pob_censada' && nationalActiveTotalPop) {
				detailLines.push({
					label: 'Participación nacional',
					value: formatPercent((rawVal / nationalActiveTotalPop) * 100)
				});
			}
			if (dptoInfo?.pob_censada && isPercent) {
				detailLines.push({ label: 'Población total', value: formatIneiCount(dptoInfo.pob_censada) });
			}
			return {
				geo_id: gid,
				nombre: String(row.nombre ?? gid),
				lon: pt.lon,
				lat: pt.lat,
				value: rawVal,
				ci_low: typeof row.ci_low === 'number' ? row.ci_low : null,
				ci_high: typeof row.ci_high === 'number' ? row.ci_high : null,
				n: denVal,
				suppressed: Boolean(row.suppressed),
				lowReliability: Boolean(row.low_reliability),
				subtitle: `${homeTopicTitle} · Censo ${yearLabel}`,
				sharePct:
					homeMetric === 'agg_pob_censada' && rawVal !== null && nationalActiveTotalPop
						? (rawVal / nationalActiveTotalPop) * 100
						: null,
				detailLines
			};
		});
	}

	if (!homeMetric.startsWith('agg_') && homeIsolatedGeoId && botSchema?.rows?.[0]) {
		const immediate = botSchema.rows[0];
		const pt = resolvePointForGeo(
			homeIsolatedGeoId,
			dptoActiveByGeoId.get(homeIsolatedGeoId),
			homeLabelPoints,
			homeFocusGeoId,
			homeFocusCenter
		);
		const detailLines: Array<{ label: string; value: string }> = [];
		if (typeof immediate.num === 'number') {
			detailLines.push({ label: 'Con cobertura', value: formatIneiCount(Math.round(immediate.num)) });
		}
		if (typeof immediate.den === 'number') {
			detailLines.push({ label: 'Total evaluado', value: formatIneiCount(Math.round(immediate.den)) });
		}
		return [
			{
				geo_id: homeIsolatedGeoId,
				nombre: homeFocusContext?.nombre ?? immediate.label ?? homeIsolatedGeoId,
				lon: pt.lon,
				lat: pt.lat,
				value: immediate.value,
				n: immediate.den ?? null,
				suppressed: false,
				lowReliability: false,
				subtitle: `${homeTopicTitle} · Censo ${yearLabel}`,
				detailLines
			}
		];
	}

	if (homeLevel !== 'departamento' && mosaicRows) {
		const filtered = homeIsolatedGeoId
			? mosaicRows.filter((r) => r.geo_id === homeIsolatedGeoId)
			: homeParentGeoId
				? mosaicRows.filter((r) => r.geo_id === homeParentGeoId || r.parent_geo_id === homeParentGeoId)
				: mosaicRows;
		return filtered.map((r) => {
			const pt = resolvePointForGeo(
				r.geo_id,
				undefined,
				homeLabelPoints,
				homeFocusGeoId,
				homeFocusCenter
			);
			const fieldVal =
				homeMetric === 'agg_hogares'
					? r.hogares
					: homeMetric === 'agg_viviendas_empadronadas'
						? r.viviendas_empadronadas
						: r.pob_censada;
			const subtitleMetric =
				homeMetric === 'agg_hogares'
					? 'Hogares censados'
					: homeMetric === 'agg_viviendas_empadronadas'
						? 'Viviendas empadronadas'
						: 'Población censada';
			const detailLines: Array<{ label: string; value: string }> = [];
			if (r.pob_censada !== null) detailLines.push({ label: 'Población', value: formatIneiCount(r.pob_censada) });
			if (r.hogares !== null) detailLines.push({ label: 'Hogares', value: formatIneiCount(r.hogares) });
			if (r.viviendas_empadronadas !== null) {
				detailLines.push({ label: 'Viviendas', value: formatIneiCount(r.viviendas_empadronadas) });
			}
			return {
				geo_id: r.geo_id,
				nombre: r.nombre,
				lon: pt.lon,
				lat: pt.lat,
				value: fieldVal,
				n: r.pob_censada,
				suppressed: false,
				lowReliability: false,
				subtitle: `${subtitleMetric} · Censo ${yearLabel}`,
				sharePct:
					r.pob_censada && nationalActiveTotalPop ? (r.pob_censada / nationalActiveTotalPop) * 100 : null,
				detailLines
			};
		});
	}

	if (homeLevel !== 'departamento' && (!homeMetric.startsWith('agg_') || !mosaicRows)) {
		return [];
	}

	const snapshot =
		homeDataset === 'censo_2017' ? dptoRowsByDataset.censo_2017 : dptoRowsByDataset.censo_2025;
	const visibleSnapshot = homeIsolatedGeoId
		? snapshot.filter((item) => item.geo_id === homeIsolatedGeoId)
		: snapshot;

	return visibleSnapshot.map((item) => {
		const pt = resolvePointForGeo(
			item.geo_id,
			item,
			homeLabelPoints,
			homeFocusGeoId,
			homeFocusCenter
		);
		const prev2017 = homeDataset === 'censo_2025' ? dpto2017ByCode.get(item.codigo) : null;
		const changePct =
			prev2017?.pob_censada && item.pob_censada
				? ((item.pob_censada - prev2017.pob_censada) / prev2017.pob_censada) * 100
				: null;
		const sharePct =
			item.pob_censada && nationalActiveTotalPop ? (item.pob_censada / nationalActiveTotalPop) * 100 : null;
		const detailLines: Array<{ label: string; value: string }> = [];
		if (item.hogares !== null) detailLines.push({ label: 'Hogares', value: formatIneiCount(item.hogares) });
		if (item.viviendas_empadronadas !== null) {
			detailLines.push({ label: 'Viviendas', value: formatIneiCount(item.viviendas_empadronadas) });
		}
		const fieldVal =
			homeMetric === 'agg_hogares'
				? item.hogares
				: homeMetric === 'agg_viviendas_empadronadas'
					? item.viviendas_empadronadas
					: item.pob_censada;
		const subtitleMetric =
			homeMetric === 'agg_hogares'
				? 'Hogares censados'
				: homeMetric === 'agg_viviendas_empadronadas'
					? 'Viviendas empadronadas'
					: 'Población censada';
		return {
			geo_id: item.geo_id,
			nombre: item.nombre,
			lon: pt.lon,
			lat: pt.lat,
			value: fieldVal,
			n: item.pob_censada,
			suppressed: false,
			lowReliability: false,
			subtitle: `${subtitleMetric} · Censo ${yearLabel}`,
			sharePct,
			changePct,
			detailLines
		};
	});
}

export interface BuildHomeSummaryInput {
	hasActiveQuery: boolean;
	isSingleFocus: boolean;
	homeCompare: string | null;
	homeDataset: 'censo_2025' | 'censo_2017';
	homeMetric: string;
	homeLevel: string;
	homeUnit: string;
	homeFocusContext: HomeMapSyncPatch['focusContext'];
	homeTerritoryCounts: HomeMapSyncPatch['territoryCounts'];
	homeMapRecords: MapFeatureDatum[];
	botSchema: VisualSchemaResult | null;
}

export function buildHomeBottomSummary(input: BuildHomeSummaryInput): HomeBottomSummary | null {
	const {
		hasActiveQuery,
		isSingleFocus,
		homeCompare,
		homeDataset,
		homeMetric,
		homeLevel,
		homeUnit,
		homeFocusContext,
		homeTerritoryCounts,
		homeMapRecords,
		botSchema
	} = input;

	if (!hasActiveQuery) return null;
	const yearLabel = homeCompare
		? 'Censos 2017 ↔ 2025'
		: homeDataset === 'censo_2025'
			? 'INEI · Censo 2025'
			: 'INEI · Censo 2017';

	if (isSingleFocus) {
		const rec = homeMapRecords[0] ?? null;
		const schemaRow = botSchema?.rows?.[0] ?? null;
		const nombre = homeFocusContext?.nombre ?? rec?.nombre ?? schemaRow?.label ?? 'Territorio';
		const subUbicacion = [
			homeFocusContext?.nombre_prov ?? schemaRow?.nombre_prov,
			homeFocusContext?.nombre_dpto ?? schemaRow?.nombre_dpto
		]
			.filter(Boolean)
			.join(', ');
		const levelText = formatGeoLevelLabel(homeFocusContext?.geo_level ?? schemaRow?.geo_level ?? homeLevel);
		const isOverview = !homeCompare && homeMetric.startsWith('agg_');
		const rawValue = rec?.value ?? schemaRow?.value ?? null;
		const num = typeof schemaRow?.num === 'number' ? schemaRow.num : null;
		const den = typeof schemaRow?.den === 'number' ? schemaRow.den : (rec?.n ?? null);
		const missing = num !== null && den !== null && den >= num ? Math.round(den - num) : null;
		return {
			mode: 'single',
			nombre,
			locationLabel: subUbicacion ? `${subUbicacion} · ${levelText}` : levelText,
			yearLabel,
			isOverview,
			rawValue,
			unit: homeUnit,
			num,
			den,
			missing,
			counts: homeTerritoryCounts,
			valueFrom: schemaRow?.value_from ?? null,
			valueTo: schemaRow?.value_to ?? null
		};
	}

	const valid = homeMapRecords
		.filter((r) => !r.suppressed && typeof r.value === 'number' && Number.isFinite(r.value))
		.sort((a, b) => (b.value ?? 0) - (a.value ?? 0));
	if (valid.length === 0) return null;

	const highest = valid[0];
	const lowest = valid[valid.length - 1];
	const avg = valid.reduce((acc, item) => acc + (item.value ?? 0), 0) / valid.length;
	return {
		mode: 'multi',
		count: valid.length,
		levelLabel: formatGeoLevelLabel(homeLevel),
		highest,
		lowest,
		avg,
		unit: homeUnit,
		yearLabel
	};
}

export type HomeMapScaleType = ChoroplethScale | null;
