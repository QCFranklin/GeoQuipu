import { describe, expect, it } from 'vitest';
import { buildMetricLatex, parseLatexToAst } from './latex-to-mathml';

describe('latex-to-mathml', () => {
	it('parses fractions, square roots, superscripts and subscripts into AST nodes', () => {
		const ast = parseLatexToAst('\\frac{\\hat{p} + z^{2}}{\\sqrt{n_{i}}}');
		expect(ast.kind).toBe('frac');
		if (ast.kind === 'frac') {
			expect(ast.den.kind).toBe('sqrt');
		}
	});

	it('parses summation with lower and upper limits as underover', () => {
		const ast = parseLatexToAst('\\sum_{i=1}^{N} x_{i}');
		expect(ast.kind).toBe('row');
		if (ast.kind === 'row') {
			expect(ast.children[0]?.kind).toBe('underover');
		}
	});

	it('builds metric LaTeX with multiplier and human-readable predicate summary', () => {
		const res = buildMetricLatex({
			metricId: 'pob_adulta_mayor',
			type: 'proportion',
			displayMultiplier: 100,
			numeratorSql: 'c5p41 >= 60',
			denominatorSql: 'c5p41 IS NOT NULL'
		});
		expect(res.mainLatex).toContain('100 \\times \\frac');
		expect(res.numCondition).toBe('c5p41 ≥ 60');
		expect(res.denCondition).toBe('c5p41 ≠ ∅');
	});
});
