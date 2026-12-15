/**
 * Escalas coropléticas, clasificación estadística (cuantiles, intervalos iguales, Fisher-Jenks)
 * y paletas seguras para daltonismo (`Viridis`, `Cividis`, `YlGnBu`, `RdBu`, `LISA`).
 */

export type PaletteId = 'viridis' | 'cividis' | 'ylgnbu' | 'rdbu';
export type ScaleMethod = 'quantiles' | 'equal_interval' | 'jenks';
export type LisaClusterCode = 'HH' | 'LL' | 'HL' | 'LH' | 'NS';

const PALETTES: Record<PaletteId, readonly string[]> = {
	viridis: ['#440154', '#414487', '#2a788e', '#22a884', '#7ad151', '#fde725'],
	cividis: ['#00204c', '#2c446e', '#575c6d', '#7c7b78', '#a69d75', '#d3c164', '#ffe945'],
	ylgnbu: ['#ffffcc', '#c7e9b4', '#7fcdbb', '#41b6c4', '#1d91c0', '#225ea8', '#0c2c84'],
	rdbu: ['#2166ac', '#67a9cf', '#d1e5f0', '#f7f7f7', '#fddbc7', '#ef8a62', '#b2182b']
};

export const PALETTE_LABELS: Record<PaletteId, string> = {
	viridis: 'Viridis (daltonismo seguro)',
	cividis: 'Cividis (daltonismo seguro)',
	ylgnbu: 'YlGnBu (ColorBrewer secuencial)',
	rdbu: 'RdBu (ColorBrewer divergente)'
};

export const LISA_CLUSTER_COLORS: Record<LisaClusterCode, string> = {
	HH: '#c81e1e',
	LL: '#1d4ed8',
	HL: '#ea580c',
	LH: '#0891b2',
	NS: '#cbd5e1'
};

export const LISA_CLUSTER_LABELS: Record<LisaClusterCode, string> = {
	HH: 'Alto-Alto (HH · Clúster positivo)',
	LL: 'Bajo-Bajo (LL · Clúster negativo)',
	HL: 'Alto-Bajo (HL · Atípico alto)',
	LH: 'Bajo-Alto (LH · Atípico bajo)',
	NS: 'No significativo (FDR)'
};

function hexToRgb(hex: string): [number, number, number] {
	const raw = hex.replace('#', '');
	const num = Number.parseInt(raw, 16);
	return [(num >> 16) & 255, (num >> 8) & 255, num & 255];
}

function rgbToHex([r, g, b]: [number, number, number]): string {
	return (
		'#' +
		[r, g, b]
			.map((ch) => Math.max(0, Math.min(255, Math.round(ch))).toString(16).padStart(2, '0'))
			.join('')
	);
}

/** Remuestrea `nClasses` colores equidistantes sobre una rampa perceptual. */
export function samplePaletteColors(palette: PaletteId, nClasses: number): string[] {
	const base = PALETTES[palette] ?? PALETTES.viridis;
	const k = Math.max(2, Math.min(9, nClasses));
	if (k === base.length) return [...base];
	const result: string[] = [];
	for (let i = 0; i < k; i += 1) {
		const t = (i / (k - 1)) * (base.length - 1);
		const lo = Math.floor(t);
		const hi = Math.min(base.length - 1, lo + 1);
		const alpha = t - lo;
		const c0 = hexToRgb(base[lo]);
		const c1 = hexToRgb(base[hi]);
		result.push(
			rgbToHex([
				c0[0] + (c1[0] - c0[0]) * alpha,
				c0[1] + (c1[1] - c0[1]) * alpha,
				c0[2] + (c1[2] - c0[2]) * alpha
			])
		);
	}
	return result;
}

export function computeQuantileBreaks(sorted: readonly number[], nClasses: number): number[] {
	if (sorted.length === 0) return [];
	const minVal = sorted[0];
	const maxVal = sorted[sorted.length - 1];
	if (minVal === maxVal) return [minVal, maxVal];
	const k = Math.max(2, Math.min(nClasses, sorted.length));
	const breaks: number[] = [minVal];
	for (let i = 1; i < k; i += 1) {
		const pos = (i / k) * (sorted.length - 1);
		const lo = Math.floor(pos);
		const hi = Math.min(sorted.length - 1, lo + 1);
		const frac = pos - lo;
		breaks.push(sorted[lo] + (sorted[hi] - sorted[lo]) * frac);
	}
	breaks.push(maxVal);
	return breaks;
}

export function computeEqualIntervalBreaks(
	sorted: readonly number[],
	nClasses: number
): number[] {
	if (sorted.length === 0) return [];
	const minVal = sorted[0];
	const maxVal = sorted[sorted.length - 1];
	if (minVal === maxVal) return [minVal, maxVal];
	const k = Math.max(2, Math.min(9, nClasses));
	const step = (maxVal - minVal) / k;
	const breaks: number[] = [minVal];
	for (let i = 1; i < k; i += 1) {
		breaks.push(minVal + step * i);
	}
	breaks.push(maxVal);
	return breaks;
}

/** Rupturas naturales de Fisher-Jenks 1D exactas (optimizadas para hasta ~2 500 distritos). */
export function computeJenksBreaks(sorted: readonly number[], nClasses: number): number[] {
	const n = sorted.length;
	if (n === 0) return [];
	if (sorted[0] === sorted[n - 1]) return [sorted[0], sorted[n - 1]];
	const distinct = Array.from(new Set(sorted));
	const k = Math.max(2, Math.min(nClasses, distinct.length, 9));
	if (distinct.length <= k) {
		return [sorted[0], ...distinct.slice(1)];
	}
	// Si n es muy grande (> 2500), submuestrear cuantiles representativos antes del DP
	const sample =
		n > 2500
			? Array.from({ length: 600 }, (_, idx) =>
					sorted[Math.min(n - 1, Math.floor((idx / 599) * (n - 1)))]
				)
			: [...sorted];
	const m = sample.length;

	const lowerClassLimits: number[][] = Array.from({ length: m + 1 }, () =>
		new Array<number>(k + 1).fill(0)
	);
	const varianceCombos: number[][] = Array.from({ length: m + 1 }, () =>
		new Array<number>(k + 1).fill(Number.POSITIVE_INFINITY)
	);

	for (let i = 1; i <= k; i += 1) {
		lowerClassLimits[1][i] = 1;
		varianceCombos[1][i] = 0;
	}

	for (let l = 2; l <= m; l += 1) {
		let sum = 0;
		let sumSquares = 0;
		let w = 0;
		for (let mIdx = 1; mIdx <= l; mIdx += 1) {
			const lowerIdx = l - mIdx + 1;
			const val = sample[lowerIdx - 1];
			w += 1;
			sum += val;
			sumSquares += val * val;
			const variance = sumSquares - (sum * sum) / w;
			const i4 = lowerIdx - 1;
			if (i4 !== 0) {
				for (let j = 2; j <= k; j += 1) {
					const candidate = variance + varianceCombos[i4][j - 1];
					if (varianceCombos[l][j] >= candidate) {
						lowerClassLimits[l][j] = lowerIdx;
						varianceCombos[l][j] = candidate;
					}
				}
			}
		}
		lowerClassLimits[l][1] = 1;
		varianceCombos[l][1] = sumSquares - (sum * sum) / w;
	}

	const kclass = new Array<number>(k + 1).fill(0);
	kclass[k] = sample[m - 1];
	kclass[0] = sample[0];
	let countNum = k;
	let cursor = m;
	while (countNum > 1) {
		const id = lowerClassLimits[cursor][countNum] - 2;
		kclass[countNum - 1] = sample[Math.max(0, id)];
		cursor = lowerClassLimits[cursor][countNum] - 1;
		countNum -= 1;
	}
	kclass[0] = sorted[0];
	kclass[k] = sorted[n - 1];
	return kclass;
}

export interface ChoroplethBin {
	index: number;
	min: number;
	max: number;
	color: string;
	count: number;
}

export interface ChoroplethScale {
	method: ScaleMethod;
	palette: PaletteId;
	breaks: number[];
	colors: string[];
	bins: ChoroplethBin[];
	colorFor: (value: number | null | undefined, qualityFlag?: string | null) => string;
}

export const SUPPRESSED_FILL_COLOR = '#e2e8f0';
export const NODATA_FILL_COLOR = '#f1f5f9';

export function buildChoroplethScale(
	rawValues: ReadonlyArray<number | null | undefined>,
	options: {
		method?: ScaleMethod;
		nClasses?: number;
		palette?: PaletteId;
	} = {}
): ChoroplethScale {
	const method = options.method ?? 'quantiles';
	const palette = options.palette ?? 'viridis';
	const clean = rawValues
		.filter((v): v is number => typeof v === 'number' && Number.isFinite(v))
		.sort((a, b) => a - b);

	if (clean.length === 0) {
		return {
			method,
			palette,
			breaks: [],
			colors: [],
			bins: [],
			colorFor: () => NODATA_FILL_COLOR
		};
	}

	const requested = options.nClasses ?? 5;
	let breaks: number[];
	if (method === 'equal_interval') {
		breaks = computeEqualIntervalBreaks(clean, requested);
	} else if (method === 'jenks') {
		breaks = computeJenksBreaks(clean, requested);
	} else {
		breaks = computeQuantileBreaks(clean, requested);
	}

	const nBins = Math.max(1, breaks.length - 1);
	const colors = samplePaletteColors(palette, nBins);
	const counts = new Array<number>(nBins).fill(0);

	const findBin = (value: number): number => {
		for (let i = 0; i < nBins; i += 1) {
			const upper = breaks[i + 1];
			if (value <= upper || i === nBins - 1) {
				return i;
			}
		}
		return nBins - 1;
	};

	for (const val of clean) {
		counts[findBin(val)] += 1;
	}

	const bins: ChoroplethBin[] = colors.map((color, idx) => ({
		index: idx,
		min: breaks[idx] ?? clean[0],
		max: breaks[idx + 1] ?? clean[clean.length - 1],
		color,
		count: counts[idx] ?? 0
	}));

	return {
		method,
		palette,
		breaks,
		colors,
		bins,
		colorFor: (value, qualityFlag) => {
			if (qualityFlag === 'suppressed') return SUPPRESSED_FILL_COLOR;
			if (value === null || value === undefined || !Number.isFinite(value)) {
				return NODATA_FILL_COLOR;
			}
			return colors[findBin(value)] ?? NODATA_FILL_COLOR;
		}
	};
}
