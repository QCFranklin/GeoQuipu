export type MathAstNode =
	| { kind: 'row'; children: MathAstNode[] }
	| { kind: 'mi'; text: string; variant?: 'normal' | 'bold' }
	| { kind: 'mn'; text: string }
	| { kind: 'mo'; text: string; large?: boolean }
	| { kind: 'mtext'; text: string }
	| { kind: 'frac'; num: MathAstNode; den: MathAstNode }
	| { kind: 'sqrt'; inner: MathAstNode }
	| { kind: 'sub'; base: MathAstNode; sub: MathAstNode }
	| { kind: 'sup'; base: MathAstNode; sup: MathAstNode }
	| { kind: 'msubsup'; base: MathAstNode; sub: MathAstNode; sup: MathAstNode }
	| { kind: 'over'; base: MathAstNode; accent: string }
	| { kind: 'under'; base: MathAstNode; under: MathAstNode }
	| { kind: 'underover'; base: MathAstNode; under: MathAstNode; over: MathAstNode };

const GREEK_MAP: Record<string, string> = {
	alpha: 'α',
	beta: 'β',
	gamma: 'γ',
	delta: 'δ',
	Delta: 'Δ',
	epsilon: 'ε',
	theta: 'θ',
	Theta: 'Θ',
	lambda: 'λ',
	mu: 'μ',
	pi: 'π',
	rho: 'ρ',
	sigma: 'σ',
	Sigma: 'Σ',
	phi: 'φ',
	chi: 'χ',
	omega: 'ω',
	Omega: 'Ω'
};

const OPERATOR_MAP: Record<string, string> = {
	pm: '±',
	mp: '∓',
	times: '×',
	cdot: '·',
	div: '÷',
	le: '≤',
	leq: '≤',
	ge: '≥',
	geq: '≥',
	neq: '≠',
	ne: '≠',
	approx: '≈',
	equiv: '≡',
	in: '∈',
	notin: '∉',
	subset: '⊂',
	subseteq: '⊆',
	to: '→',
	rightarrow: '→',
	leftrightarrow: '↔',
	implies: '⇒',
	iff: '⇔',
	land: '∧',
	lor: '∨',
	neg: '¬',
	emptyset: '∅',
	varnothing: '∅',
	infty: '∞',
	forall: '∀',
	exists: '∃',
	sum: '∑',
	prod: '∏',
	quad: '  ',
	qquad: '  ',
	',': ' ',
	';': ' '
};

const ACCENT_MAP: Record<string, string> = {
	hat: '^',
	bar: '¯',
	tilde: '~',
	vec: '→'
};

class LatexParser {
	private pos = 0;

	constructor(private readonly src: string) {}

	private skipWs(): void {
		while (this.pos < this.src.length && /\s/.test(this.src[this.pos])) {
			this.pos += 1;
		}
	}

	private readBracedText(): string {
		this.skipWs();
		if (this.src[this.pos] !== '{') {
			const ch = this.src[this.pos] ?? '';
			this.pos += 1;
			return ch;
		}
		this.pos += 1;
		let depth = 1;
		let out = '';
		while (this.pos < this.src.length && depth > 0) {
			const ch = this.src[this.pos];
			this.pos += 1;
			if (ch === '{') {
				depth += 1;
				out += ch;
			} else if (ch === '}') {
				depth -= 1;
				if (depth > 0) out += ch;
			} else {
				out += ch;
			}
		}
		return out;
	}

	private readCommandName(): string {
		this.pos += 1;
		if (this.pos >= this.src.length) return '';
		const first = this.src[this.pos];
		if (!/[A-Za-z]/.test(first)) {
			this.pos += 1;
			return first;
		}
		let name = '';
		while (this.pos < this.src.length && /[A-Za-z]/.test(this.src[this.pos])) {
			name += this.src[this.pos];
			this.pos += 1;
		}
		return name;
	}

	private parseAtom(): MathAstNode {
		this.skipWs();
		if (this.pos >= this.src.length) return { kind: 'row', children: [] };
		const ch = this.src[this.pos];

		if (ch === '{') {
			this.pos += 1;
			const inner = this.parseSequence('}');
			if (this.src[this.pos] === '}') this.pos += 1;
			return inner;
		}

		if (ch === '\\') {
			const cmd = this.readCommandName();
			if (cmd === 'left' || cmd === 'right') {
				this.skipWs();
				const delim = this.src[this.pos] ?? '';
				if (delim === '\\') {
					const esc = this.readCommandName();
					return { kind: 'mo', text: esc === '{' ? '{' : esc === '}' ? '}' : esc };
				}
				this.pos += 1;
				return delim === '.' ? { kind: 'row', children: [] } : { kind: 'mo', text: delim };
			}
			if (cmd === 'frac') {
				return { kind: 'frac', num: this.parseAtom(), den: this.parseAtom() };
			}
			if (cmd === 'sqrt') {
				return { kind: 'sqrt', inner: this.parseAtom() };
			}
			if (cmd === 'text' || cmd === 'mathrm') {
				const txt = this.readBracedText().replace(/\\_/g, '_');
				return { kind: cmd === 'mathrm' ? 'mi' : 'mtext', text: txt, variant: 'normal' };
			}
			if (cmd === 'mathbf' || cmd === 'boldsymbol') {
				const txt = this.readBracedText();
				return { kind: 'mi', text: txt, variant: 'bold' };
			}
			if (ACCENT_MAP[cmd]) {
				return { kind: 'over', base: this.parseAtom(), accent: ACCENT_MAP[cmd] };
			}
			if (GREEK_MAP[cmd]) {
				return { kind: 'mi', text: GREEK_MAP[cmd] };
			}
			if (OPERATOR_MAP[cmd]) {
				return { kind: 'mo', text: OPERATOR_MAP[cmd], large: cmd === 'sum' || cmd === 'prod' };
			}
			return { kind: 'mi', text: cmd };
		}

		if (/[0-9]/.test(ch)) {
			let num = '';
			while (this.pos < this.src.length && /[0-9.]/.test(this.src[this.pos])) {
				num += this.src[this.pos];
				this.pos += 1;
			}
			return { kind: 'mn', text: num };
		}

		if (/[A-Za-z]/.test(ch)) {
			this.pos += 1;
			return { kind: 'mi', text: ch };
		}

		this.pos += 1;
		return { kind: 'mo', text: ch };
	}

	private parseScriptedAtom(): MathAstNode {
		const base = this.parseAtom();
		let sub: MathAstNode | null = null;
		let sup: MathAstNode | null = null;

		for (let i = 0; i < 2; i++) {
			this.skipWs();
			if (this.src[this.pos] === '_' && !sub) {
				this.pos += 1;
				sub = this.parseAtom();
			} else if (this.src[this.pos] === '^' && !sup) {
				this.pos += 1;
				sup = this.parseAtom();
			}
		}

		const isLargeOp = base.kind === 'mo' && Boolean(base.large);
		if (isLargeOp && sub && sup) return { kind: 'underover', base, under: sub, over: sup };
		if (isLargeOp && sub) return { kind: 'under', base, under: sub };
		if (sub && sup) return { kind: 'msubsup', base, sub, sup };
		if (sub) return { kind: 'sub', base, sub };
		if (sup) return { kind: 'sup', base, sup };
		return base;
	}

	parseSequence(stopChar?: string): MathAstNode {
		const children: MathAstNode[] = [];
		while (this.pos < this.src.length) {
			this.skipWs();
			if (this.pos >= this.src.length) break;
			if (stopChar && this.src[this.pos] === stopChar) break;
			children.push(this.parseScriptedAtom());
		}
		if (children.length === 1) return children[0];
		return { kind: 'row', children };
	}
}

export function parseLatexToAst(latex: string): MathAstNode {
	return new LatexParser(latex.trim()).parseSequence();
}

function sqlPredicateToMathText(sql: string): string {
	return sql
		.replace(/\s+/g, ' ')
		.replace(/IS NOT NULL/gi, '≠ ∅')
		.replace(/IS NULL/gi, '= ∅')
		.replace(/\bBETWEEN\s+(\d+)\s+AND\s+(\d+)/gi, '∈ [$1, $2]')
		.replace(/\bAND\b/gi, '∧')
		.replace(/\bOR\b/gi, '∨')
		.replace(/>=/g, '≥')
		.replace(/<=/g, '≤')
		.replace(/!=/g, '≠')
		.trim();
}

export function buildMetricLatex(params: {
	metricId: string;
	type: string;
	displayMultiplier: number;
	numeratorSql?: string | null;
	denominatorSql?: string | null;
}): { mainLatex: string; numCondition: string | null; denCondition: string | null } {
	const { metricId, type, displayMultiplier, numeratorSql, denominatorSql } = params;
	const shortName = metricId.replace(/_/g, '\\_');
	const multPrefix = displayMultiplier === 100 ? '100 \\times ' : '';

	if (type === 'count') {
		return {
			mainLatex: `\\hat{N}_{\\text{${shortName}}} = \\sum_{i \\in U} \\mathbf{1}\\left(A_i\\right)`,
			numCondition: numeratorSql ? sqlPredicateToMathText(numeratorSql) : null,
			denCondition: denominatorSql ? sqlPredicateToMathText(denominatorSql) : null
		};
	}

	return {
		mainLatex: `\\hat{\\theta}_{\\text{${shortName}}} = ${multPrefix}\\frac{\\sum_{i \\in U} \\mathbf{1}\\left(A_i\\right)}{\\sum_{i \\in U} \\mathbf{1}\\left(D_i\\right)}`,
		numCondition: numeratorSql ? sqlPredicateToMathText(numeratorSql) : null,
		denCondition: denominatorSql ? sqlPredicateToMathText(denominatorSql) : null
	};
}
