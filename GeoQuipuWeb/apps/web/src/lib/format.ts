/** Formateadores numéricos siguiendo estándar INEI (`es-PE`, `CONV-00 §6`). */

const countFormatter = new Intl.NumberFormat('es-PE', {
	maximumFractionDigits: 0
});

const percentFormatter = new Intl.NumberFormat('es-PE', {
	minimumFractionDigits: 1,
	maximumFractionDigits: 1
});

const decimalFormatter2 = new Intl.NumberFormat('es-PE', {
	minimumFractionDigits: 2,
	maximumFractionDigits: 2
});

const decimalFormatter3 = new Intl.NumberFormat('es-PE', {
	minimumFractionDigits: 3,
	maximumFractionDigits: 3
});

/** Formatea conteos enteros para publicaciones INEI. */
export function formatIneiCount(value: number): string {
	return countFormatter.format(value);
}

/** Formatea conteos opcionales devolviendo `N/D` cuando son nulos o suprimidos. */
export function formatOptionalCount(value: number | null | undefined): string {
	if (value === null || value === undefined || Number.isNaN(value)) return 'N/D';
	return countFormatter.format(value);
}

/** Formatea un porcentaje expresado en escala 0..100 con un decimal. */
export function formatPercent(value: number): string {
	return `${percentFormatter.format(value)}%`;
}

export function formatDecimal(value: number | null | undefined, digits: 1 | 2 | 3 = 2): string {
	if (value === null || value === undefined || Number.isNaN(value)) return 'N/D';
	if (digits === 1) return percentFormatter.format(value);
	if (digits === 3) return decimalFormatter3.format(value);
	return decimalFormatter2.format(value);
}

export function formatPpDelta(value: number | null | undefined): string {
	if (value === null || value === undefined || Number.isNaN(value)) return 'N/D';
	const sign = value > 0 ? '+' : '';
	return `${sign}${percentFormatter.format(value)} p.p.`;
}

export function formatSignedPercent(value: number | null | undefined): string {
	if (value === null || value === undefined || Number.isNaN(value)) return 'N/D';
	const sign = value > 0 ? '+' : '';
	return `${sign}${percentFormatter.format(value)}%`;
}

export function formatMetricValue(
	value: number | null | undefined,
	unit = 'percent',
	qualityFlag?: string | null
): string {
	if (qualityFlag === 'suppressed') return 'Suprimido (< umbral)';
	if (value === null || value === undefined || Number.isNaN(value)) return 'N/D';
	if (unit === 'percent') return formatPercent(value);
	if (unit === 'pct') return formatSignedPercent(value);
	if (unit === 'pp') return formatPpDelta(value);
	if (unit === 'count' || unit === 'persons' || unit === 'households') {
		return formatIneiCount(Math.round(value));
	}
	if (unit === 'monetary_pen') {
		return `S/ ${formatDecimal(value, 2)}`;
	}
	return formatDecimal(value, 2);
}

const GEO_LEVEL_LABELS: Record<string, string> = {
	pais: 'Nacional',
	departamento: 'Departamento',
	provincia: 'Provincia',
	distrito: 'Distrito',
	centro_poblado: 'Centro poblado',
	zona: 'Zona censal',
	manzana: 'Manzana censal'
};

export function formatGeoLevelLabel(level: string): string {
	return GEO_LEVEL_LABELS[level] ?? level;
}

const DATASET_LABELS: Record<string, string> = {
	censo_2017: 'Censo INEI 2017',
	censo_2025: 'Censo INEI 2025'
};

export function formatDatasetLabel(datasetId: string): string {
	return DATASET_LABELS[datasetId] ?? datasetId;
}

const QUALITY_LABELS: Record<string, string> = {
	ok: 'Confiable',
	low_reliability: 'Baja confiabilidad (n < 30)',
	suppressed: 'Suprimido por secreto estadístico',
	not_comparable: 'No comparable entre operativos'
};

export function formatQualityLabel(flag: string | null | undefined): string {
	if (!flag) return 'Oficial';
	return QUALITY_LABELS[flag] ?? flag;
}
