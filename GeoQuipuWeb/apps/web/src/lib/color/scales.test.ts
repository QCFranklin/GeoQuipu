import { describe, expect, it } from 'vitest';
import {
	buildChoroplethScale,
	computeEqualIntervalBreaks,
	computeJenksBreaks,
	computeQuantileBreaks,
	NODATA_FILL_COLOR,
	samplePaletteColors,
	SUPPRESSED_FILL_COLOR
} from './scales';

describe('scales', () => {
	it('interpolates palette colors with exact requested count', () => {
		const colors = samplePaletteColors('viridis', 5);
		expect(colors).toHaveLength(5);
		for (const hex of colors) {
			expect(hex).toMatch(/^#[0-9a-f]{6}$/i);
		}
		expect(samplePaletteColors('cividis', 0)).toEqual(['#00204c', '#ffe945']);
	});

	it('computes monotonic quantile and equal interval breaks', () => {
		const sorted = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100];
		const qBreaks = computeQuantileBreaks(sorted, 5);
		expect(qBreaks[0]).toBe(10);
		expect(qBreaks[qBreaks.length - 1]).toBe(100);
		for (let i = 1; i < qBreaks.length; i += 1) {
			expect(qBreaks[i]).toBeGreaterThanOrEqual(qBreaks[i - 1]);
		}

		const eqBreaks = computeEqualIntervalBreaks(sorted, 3);
		expect(eqBreaks).toHaveLength(4);
		expect(eqBreaks[0]).toBeCloseTo(10, 6);
		expect(eqBreaks[1]).toBeCloseTo(40, 6);
		expect(eqBreaks[2]).toBeCloseTo(70, 6);
		expect(eqBreaks[3]).toBeCloseTo(100, 6);
	});

	it('computes Fisher-Jenks natural breaks separating clear clusters', () => {
		const clustered = [1, 2, 3, 20, 21, 22, 90, 92, 95];
		const jenks = computeJenksBreaks(clustered, 3);
		expect(jenks).toHaveLength(4);
		expect(jenks[0]).toBe(1);
		expect(jenks[jenks.length - 1]).toBe(95);
		expect(jenks[1]).toBeLessThanOrEqual(20);
		expect(jenks[2]).toBeLessThanOrEqual(90);
	});

	it('handles suppressed, null, and valid observations cleanly in buildChoroplethScale', () => {
		const scale = buildChoroplethScale([null, 12.5, 45.0, 88.2, undefined], {
			method: 'quantiles',
			nClasses: 3,
			palette: 'ylgnbu'
		});
		expect(scale.bins.length).toBeGreaterThan(0);
		expect(scale.colorFor(50, 'suppressed')).toBe(SUPPRESSED_FILL_COLOR);
		expect(scale.colorFor(null, null)).toBe(NODATA_FILL_COLOR);
		expect(scale.colorFor(Number.NaN, null)).toBe(NODATA_FILL_COLOR);
		expect(scale.colorFor(45.0, null)).toMatch(/^#[0-9a-f]{6}$/i);

		const totalCount = scale.bins.reduce((acc, bin) => acc + bin.count, 0);
		expect(totalCount).toBe(3);
	});
});
