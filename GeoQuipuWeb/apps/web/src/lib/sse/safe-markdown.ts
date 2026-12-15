export type InlineToken =
	| { kind: 'text'; text: string }
	| { kind: 'bold'; text: string }
	| { kind: 'italic'; text: string }
	| { kind: 'code'; text: string };

export type MarkdownBlock =
	| { kind: 'heading'; level: 1 | 2 | 3; tokens: InlineToken[] }
	| { kind: 'paragraph'; tokens: InlineToken[] }
	| { kind: 'list'; ordered: boolean; items: InlineToken[][] }
	| { kind: 'codeblock'; lang: string; code: string }
	| { kind: 'table'; headers: InlineToken[][]; rows: InlineToken[][][] };

/**
 * Tokeniza formato inline (`**negrita**`, `*itálica*`, `` `código` ``) sin inyección HTML.
 */
export function parseInlineMarkdown(text: string): InlineToken[] {
	const tokens: InlineToken[] = [];
	const pattern = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g;
	let lastIndex = 0;

	for (const match of text.matchAll(pattern)) {
		const idx = match.index ?? 0;
		if (idx > lastIndex) {
			tokens.push({ kind: 'text', text: text.slice(lastIndex, idx) });
		}
		const raw = match[0];
		if (raw.startsWith('**') && raw.endsWith('**')) {
			tokens.push({ kind: 'bold', text: raw.slice(2, -2) });
		} else if (raw.startsWith('`') && raw.endsWith('`')) {
			tokens.push({ kind: 'code', text: raw.slice(1, -1) });
		} else if (raw.startsWith('*') && raw.endsWith('*')) {
			tokens.push({ kind: 'italic', text: raw.slice(1, -1) });
		} else {
			tokens.push({ kind: 'text', text: raw });
		}
		lastIndex = idx + raw.length;
	}

	if (lastIndex < text.length) {
		tokens.push({ kind: 'text', text: text.slice(lastIndex) });
	}
	return tokens;
}

function splitTableRow(line: string): string[] {
	return line
		.trim()
		.replace(/^\|/, '')
		.replace(/\|$/, '')
		.split('|')
		.map((cell) => cell.trim());
}

function isTableSeparator(line: string): boolean {
	const trimmed = line.trim();
	return /^\|?(\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?$/.test(trimmed);
}

/**
 * Convierte respuesta Markdown de QuipuBot en bloques estructurales seguros para renderizar en Svelte.
 */
export function parseSafeMarkdown(markdown: string): MarkdownBlock[] {
	const lines = markdown.replace(/\r\n/g, '\n').split('\n');
	const blocks: MarkdownBlock[] = [];

	let i = 0;
	while (i < lines.length) {
		const line = lines[i] ?? '';
		const trimmed = line.trim();

		if (!trimmed) {
			i += 1;
			continue;
		}

		// Bloque de código ```
		if (trimmed.startsWith('```')) {
			const lang = trimmed.slice(3).trim();
			const codeLines: string[] = [];
			i += 1;
			while (i < lines.length && !(lines[i] ?? '').trim().startsWith('```')) {
				codeLines.push(lines[i] ?? '');
				i += 1;
			}
			i += 1;
			blocks.push({ kind: 'codeblock', lang, code: codeLines.join('\n') });
			continue;
		}

		// Encabezados # / ## / ###
		const headingMatch = /^(#{1,3})\s+(.+)$/.exec(trimmed);
		if (headingMatch) {
			const level = Math.min(3, headingMatch[1].length) as 1 | 2 | 3;
			blocks.push({ kind: 'heading', level, tokens: parseInlineMarkdown(headingMatch[2]) });
			i += 1;
			continue;
		}

		// Tablas Markdown simples (`| col | col |`)
		if (
			trimmed.includes('|') &&
			i + 1 < lines.length &&
			isTableSeparator(lines[i + 1] ?? '')
		) {
			const headers = splitTableRow(trimmed).map(parseInlineMarkdown);
			i += 2;
			const rows: InlineToken[][][] = [];
			while (i < lines.length && (lines[i] ?? '').trim().includes('|')) {
				const rowText = (lines[i] ?? '').trim();
				if (!rowText) break;
				rows.push(splitTableRow(rowText).map(parseInlineMarkdown));
				i += 1;
			}
			blocks.push({ kind: 'table', headers, rows });
			continue;
		}

		// Listas con viñetas (- o *) o numeradas (1.)
		const isBullet = /^[-*]\s+/.test(trimmed);
		const isOrdered = /^\d+\.\s+/.test(trimmed);
		if (isBullet || isOrdered) {
			const ordered = isOrdered;
			const items: InlineToken[][] = [];
			while (i < lines.length) {
				const itemTrimmed = (lines[i] ?? '').trim();
				const itemMatch = ordered
					? /^\d+\.\s+(.+)$/.exec(itemTrimmed)
					: /^[-*]\s+(.+)$/.exec(itemTrimmed);
				if (!itemMatch) break;
				items.push(parseInlineMarkdown(itemMatch[1]));
				i += 1;
			}
			blocks.push({ kind: 'list', ordered, items });
			continue;
		}

		// Párrafo continuo hasta línea en blanco o nuevo bloque
		const paraLines: string[] = [trimmed];
		i += 1;
		while (i < lines.length) {
			const next = (lines[i] ?? '').trim();
			if (
				!next ||
				next.startsWith('```') ||
				/^#{1,3}\s+/.test(next) ||
				/^[-*]\s+/.test(next) ||
				/^\d+\.\s+/.test(next)
			) {
				break;
			}
			paraLines.push(next);
			i += 1;
		}
		blocks.push({ kind: 'paragraph', tokens: parseInlineMarkdown(paraLines.join(' ')) });
	}

	return blocks;
}
