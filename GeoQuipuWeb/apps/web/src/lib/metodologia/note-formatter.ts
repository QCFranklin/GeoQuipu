export interface InlineRun {
	kind: 'text' | 'bold' | 'code';
	text: string;
}

export type NoteBlock =
	| { kind: 'heading'; level: number; runs: InlineRun[] }
	| { kind: 'list'; items: InlineRun[][] }
	| { kind: 'paragraph'; runs: InlineRun[] };

function parseInlineRuns(line: string): InlineRun[] {
	const runs: InlineRun[] = [];
	const regex = /(\*\*[^*]+\*\*|`[^`]+`)/g;
	let lastIdx = 0;
	for (const match of line.matchAll(regex)) {
		const idx = match.index ?? 0;
		if (idx > lastIdx) {
			runs.push({ kind: 'text', text: line.slice(lastIdx, idx) });
		}
		const token = match[0];
		if (token.startsWith('**')) {
			runs.push({ kind: 'bold', text: token.slice(2, -2).replace(/`/g, '') });
		} else {
			runs.push({ kind: 'code', text: token.slice(1, -1) });
		}
		lastIdx = idx + token.length;
	}
	if (lastIdx < line.length) {
		runs.push({ kind: 'text', text: line.slice(lastIdx) });
	}
	return runs;
}

export function parseMethodologyNote(markdown: string): NoteBlock[] {
	const blocks: NoteBlock[] = [];
	const lines = markdown.split(/\r?\n/);
	let currentList: InlineRun[][] = [];
	let paragraphLines: string[] = [];

	function flushList(): void {
		if (currentList.length > 0) {
			blocks.push({ kind: 'list', items: currentList });
			currentList = [];
		}
	}

	function flushParagraph(): void {
		if (paragraphLines.length > 0) {
			blocks.push({ kind: 'paragraph', runs: parseInlineRuns(paragraphLines.join(' ')) });
			paragraphLines = [];
		}
	}

	for (const rawLine of lines) {
		const trimmed = rawLine.trim();
		if (!trimmed) {
			flushParagraph();
			flushList();
			continue;
		}
		const headingMatch = /^(#{1,3})\s+(.*)$/.exec(trimmed);
		if (headingMatch) {
			flushParagraph();
			flushList();
			blocks.push({
				kind: 'heading',
				level: headingMatch[1].length,
				runs: parseInlineRuns(headingMatch[2])
			});
			continue;
		}
		if (trimmed.startsWith('- ') || trimmed.startsWith('* ')) {
			flushParagraph();
			currentList.push(parseInlineRuns(trimmed.slice(2)));
			continue;
		}
		flushList();
		paragraphLines.push(trimmed);
	}

	flushParagraph();
	flushList();
	return blocks;
}
