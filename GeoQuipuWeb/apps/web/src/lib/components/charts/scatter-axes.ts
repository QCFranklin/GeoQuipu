import { formatDecimal, formatIneiCount } from '$lib/format';

export interface ScatterDatum {
	geo_id: string;
	label: string;
	x: number;
	y: number;
	category?: number;
	categoryLabel?: string;
}

export interface ScatterTick {
	value: number;
	ndc: number;
	label: string;
}

export interface ScatterViewTransform {
	sx: number;
	sy: number;
	tx: number;
	ty: number;
}

export interface ScatterComputedAxes {
	minX: number;
	maxX: number;
	minY: number;
	maxY: number;
	ticksX: ScatterTick[];
	ticksY: ScatterTick[];
	zeroNdcX: number | null;
	zeroNdcY: number | null;
	coords: Array<[number, number, number]>;
}

export const DEFAULT_VIEW_TRANSFORM: ScatterViewTransform = { sx: 1, sy: 1, tx: 0, ty: 0 };

const NDC_HALF_SPAN = 0.86;

function toNdc(value: number, min: number, max: number): number {
	const span = max - min;
	if (!Number.isFinite(span) || span <= 0) return 0;
	return -NDC_HALF_SPAN + 2 * NDC_HALF_SPAN * ((value - min) / span);
}

function niceStep(range: number, targetTicks: number): number {
	if (!Number.isFinite(range) || range <= 0) return 1;
	const rough = range / Math.max(1, targetTicks - 1);
	const exp = Math.floor(Math.log10(rough));
	const base = 10 ** exp;
	const frac = rough / base;
	if (frac <= 1.2) return base;
	if (frac <= 2.2) return 2 * base;
	if (frac <= 5.5) return 5 * base;
	return 10 * base;
}

function computeNiceTicks(min: number, max: number, targetTicks = 5): number[] {
	if (!Number.isFinite(min) || !Number.isFinite(max)) return [];
	if (Math.abs(max - min) < 1e-9) return [min];
	const step = niceStep(max - min, targetTicks);
	const start = Math.ceil((min - step * 1e-6) / step) * step;
	const ticks: number[] = [];
	for (let v = start; v <= max + step * 1e-6 && ticks.length < 10; v += step) {
		ticks.push(Math.abs(v) < step * 1e-6 ? 0 : Number(v.toPrecision(10)));
	}
	return ticks;
}

function computeLog10Ticks(minLog: number, maxLog: number): number[] {
	const span = maxLog - minLog;
	const multipliers = span < 2.6 ? [1, 3] : [1];
	const minExp = Math.floor(minLog) - 1;
	const maxExp = Math.ceil(maxLog) + 1;
	const ticks: number[] = [];
	for (let exp = minExp; exp <= maxExp; exp++) {
		for (const m of multipliers) {
			const logVal = exp + Math.log10(m);
			if (logVal >= minLog + 0.04 && logVal <= maxLog - 0.04) {
				ticks.push(logVal);
			}
		}
	}
	if (ticks.length < 2) {
		return [Number(minLog.toFixed(2)), Number(((minLog + maxLog) / 2).toFixed(2)), Number(maxLog.toFixed(2))];
	}
	return ticks;
}

export function formatCompactCount(value: number): string {
	const abs = Math.abs(value);
	if (abs >= 1_000_000) {
		const scaled = value / 1_000_000;
		const nearInt = Math.abs(scaled - Math.round(scaled)) < 0.05;
		return `${abs >= 10_000_000 || nearInt ? formatIneiCount(Math.round(scaled)) : formatDecimal(scaled, 1)} M`;
	}
	if (abs >= 1_000) {
		const scaled = value / 1_000;
		const nearInt = Math.abs(scaled - Math.round(scaled)) < 0.05;
		return `${abs >= 10_000 || nearInt ? formatIneiCount(Math.round(scaled)) : formatDecimal(scaled, 1)} mil`;
	}
	return abs >= 10 ? formatIneiCount(Math.round(value)) : formatDecimal(value, 1);
}

export function formatTickValue(value: number, opts: { isLog10?: boolean; unit?: string }): string {
	if (opts.isLog10) {
		return formatCompactCount(10 ** value);
	}
	if (opts.unit === 'percent') {
		return `${Math.abs(value) < 10 && value % 1 !== 0 ? formatDecimal(value, 1) : formatIneiCount(Math.round(value))}%`;
	}
	if (opts.unit === 'count') {
		return formatCompactCount(value);
	}
	if (opts.unit === 'ratio') {
		return formatDecimal(value, 2);
	}
	const abs = Math.abs(value);
	if (abs >= 1000) return formatCompactCount(value);
	return formatDecimal(value, abs < 2 && abs !== 0 ? 2 : 1);
}

export function formatTooltipCoords(
	datum: ScatterDatum,
	opts: { xIsLog10?: boolean; xUnit?: string; yUnit?: string }
): string {
	const xText = opts.xIsLog10
		? `${formatIneiCount(Math.round(10 ** datum.x))} hab.`
		: opts.xUnit === 'percent'
			? `${formatDecimal(datum.x, 1)}%`
			: opts.xUnit === 'ratio'
				? formatDecimal(datum.x, 3)
				: formatDecimal(datum.x, 2);
	const yText =
		opts.yUnit === 'percent'
			? `${formatDecimal(datum.y, 1)}%`
			: opts.yUnit === 'count'
				? formatIneiCount(Math.round(datum.y))
				: opts.yUnit === 'ratio'
					? formatDecimal(datum.y, 3)
					: formatDecimal(datum.y, 2);
	return `X: ${xText} · Y: ${yText}`;
}

export function computeScatterAxes(
	list: ReadonlyArray<ScatterDatum>,
	options: { showQuadrantAxes?: boolean; xIsLog10?: boolean; xUnit?: string; yUnit?: string } = {}
): ScatterComputedAxes {
	if (list.length === 0) {
		return {
			minX: 0,
			maxX: 1,
			minY: 0,
			maxY: 1,
			ticksX: [],
			ticksY: [],
			zeroNdcX: null,
			zeroNdcY: null,
			coords: []
		};
	}

	let rawMinX = Number.POSITIVE_INFINITY;
	let rawMaxX = Number.NEGATIVE_INFINITY;
	let rawMinY = Number.POSITIVE_INFINITY;
	let rawMaxY = Number.NEGATIVE_INFINITY;
	for (const p of list) {
		if (p.x < rawMinX) rawMinX = p.x;
		if (p.x > rawMaxX) rawMaxX = p.x;
		if (p.y < rawMinY) rawMinY = p.y;
		if (p.y > rawMaxY) rawMaxY = p.y;
	}

	let minX: number;
	let maxX: number;
	let minY: number;
	let maxY: number;

	if (options.showQuadrantAxes) {
		const absX = Math.max(Math.abs(rawMinX), Math.abs(rawMaxX), 0.5) * 1.08;
		const absY = Math.max(Math.abs(rawMinY), Math.abs(rawMaxY), 0.5) * 1.08;
		minX = -absX;
		maxX = absX;
		minY = -absY;
		maxY = absY;
	} else {
		const padX = (rawMaxX - rawMinX || 1) * 0.06;
		const padY = (rawMaxY - rawMinY || 1) * 0.08;
		minX = rawMinX - padX;
		maxX = rawMaxX + padX;
		minY = options.yUnit === 'percent' && rawMinY >= 0 ? Math.max(0, rawMinY - padY) : rawMinY - padY;
		maxY = options.yUnit === 'percent' && rawMaxY <= 100 ? Math.min(100, rawMaxY + padY) : rawMaxY + padY;
	}

	const rawTicksX = options.xIsLog10 ? computeLog10Ticks(minX, maxX) : computeNiceTicks(minX, maxX, 5);
	const rawTicksY = computeNiceTicks(minY, maxY, 5);

	const ticksX: ScatterTick[] = rawTicksX.map((value) => ({
		value,
		ndc: toNdc(value, minX, maxX),
		label: formatTickValue(value, { isLog10: options.xIsLog10, unit: options.xUnit })
	}));
	const ticksY: ScatterTick[] = rawTicksY.map((value) => ({
		value,
		ndc: toNdc(value, minY, maxY),
		label: formatTickValue(value, { unit: options.yUnit })
	}));

	const coords: Array<[number, number, number]> = list.map((p) => [
		toNdc(p.x, minX, maxX),
		toNdc(p.y, minY, maxY),
		p.category ?? 0
	]);

	return {
		minX,
		maxX,
		minY,
		maxY,
		ticksX,
		ticksY,
		zeroNdcX: minX <= 0 && maxX >= 0 ? toNdc(0, minX, maxX) : null,
		zeroNdcY: minY <= 0 && maxY >= 0 ? toNdc(0, minY, maxY) : null,
		coords
	};
}

export function ndcToPlotPercent(
	ndc: number,
	vt: ScatterViewTransform,
	axis: 'x' | 'y'
): number {
	if (axis === 'x') {
		return (ndc * vt.sx + vt.tx + 1) * 50;
	}
	return (1 - (ndc * vt.sy + vt.ty)) * 50;
}
