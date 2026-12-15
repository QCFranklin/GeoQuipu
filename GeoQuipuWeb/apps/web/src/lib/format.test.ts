import { describe, expect, it } from 'vitest';
import { formatIneiCount, formatPercent } from './format';

describe('format utilities', () => {
	it('formats INEI counts using es-PE separators', () => {
		const formatted = formatIneiCount(1893);
		expect(formatted).toContain('1');
		expect(formatted).toContain('893');
	});

	it('formats percentages with one decimal and % suffix', () => {
		expect(formatPercent(84.64)).toMatch(/^84[.,]6%$/);
	});
});
