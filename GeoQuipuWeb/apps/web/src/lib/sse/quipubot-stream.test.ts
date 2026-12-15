import { describe, expect, it, vi } from 'vitest';
import { parseSseFrame, parseSseStream, streamQuipuBotTurn, type QuipuBotSseEvent } from './quipubot-stream';
import { parseSafeMarkdown } from './safe-markdown';

describe('quipubot-stream SSE parser and safe Markdown', () => {
	it('parses individual SSE frames across all QuipuBot event types', () => {
		const toolStart = parseSseFrame(
			'event: tool_start\ndata: {"tool_call_id":"tc-1","tool":"resolve_territory","args":{"query":"Puno"}}'
		);
		expect(toolStart).toEqual({
			type: 'tool_start',
			data: { tool_call_id: 'tc-1', tool: 'resolve_territory', args: { query: 'Puno' } }
		});

		const uiAction = parseSseFrame(
			'event: ui_action\ndata: {"type":"update_map","payload":{"metric_id":"agua_red_publica","harmonized":true}}'
		);
		expect(uiAction?.type).toBe('ui_action');
		if (uiAction?.type === 'ui_action') {
			expect(uiAction.data.type).toBe('update_map');
			expect(uiAction.data.payload.harmonized).toBe(true);
		}

		const decisionCard = parseSseFrame(
			'event: decision_card\ndata: {"headline":"Pobreza en Cusco: 24.1%","meaning_plain":"Porcentaje de personas bajo la línea de pobreza.","trust_level":"media","badge_label":"Encuesta ENAHO (nivel departamental)","caveats":["Nivel departamental"],"followups":["Comparar con el país"]}'
		);
		expect(decisionCard?.type).toBe('decision_card');
		if (decisionCard?.type === 'decision_card') {
			expect(decisionCard.data.trust_level).toBe('media');
			expect(decisionCard.data.followups).toEqual(['Comparar con el país']);
		}

		expect(parseSseFrame(': keepalive')).toBeNull();
	});

	it('decodes chunked ReadableStream SSE frames spanning UTF-8 boundaries and CRLF', async () => {
		const encoder = new TextEncoder();
		const chunks = [
			'event: tool_start\r\ndata: {"tool_call_id":"1","tool":"compare_intercensal"}\r\n\r\nevent: text_',
			'delta\r\ndata: {"delta":"En **Puno**, el acceso "}\r\n\r\n',
			'event: text_delta\nd',
			'ata: {"delta":"subió entre 2017 y 2025."}\n\n',
			'event: done\ndata: {"session_id":"s-42","status":"ok","latency_ms":125}\n\n'
		];

		const stream = new ReadableStream<Uint8Array>({
			start(controller) {
				for (const chunk of chunks) {
					controller.enqueue(encoder.encode(chunk));
				}
				controller.close();
			}
		});

		const collected: QuipuBotSseEvent[] = [];
		for await (const evt of parseSseStream(stream)) {
			collected.push(evt);
		}

		expect(collected.map((e) => e.type)).toEqual([
			'tool_start',
			'text_delta',
			'text_delta',
			'done'
		]);
		const fullText = collected
			.filter((e): e is Extract<QuipuBotSseEvent, { type: 'text_delta' }> => e.type === 'text_delta')
			.map((e) => e.data.delta)
			.join('');
		expect(fullText).toBe('En **Puno**, el acceso subió entre 2017 y 2025.');
	});

	it('handles HTTP error payloads gracefully in streamQuipuBotTurn', async () => {
		const mockFetch = vi.fn(async () => {
			return new Response(
				JSON.stringify({ detail: { code: 'RATE_LIMITED', message: 'Demasiadas consultas' } }),
				{ status: 429, headers: { 'Content-Type': 'application/json' } }
			);
		}) as unknown as typeof fetch;

		const events: QuipuBotSseEvent[] = [];
		await streamQuipuBotTurn(
			{ message: 'Hola' },
			{
				fetchFn: mockFetch,
				onEvent: (evt) => {
					events.push(evt);
				}
			}
		);

		expect(events).toEqual([
			{ type: 'error', data: { code: 'RATE_LIMITED', message: 'Demasiadas consultas' } }
		]);
	});

	it('parses headings, lists, tables, and inline styling safely without raw HTML injection', () => {
		const md = [
			'### Resumen de Puno',
			'Acceso a **agua potable** (`agg_pob_censada`) con <script>alert(1)</script> neutralizado.',
			'- Fila A: *estable*',
			'- Fila B: `distrito:210101`',
			'',
			'| Año | Valor |',
			'| --- | --- |',
			'| 2017 | 42.1 |'
		].join('\n');

		const blocks = parseSafeMarkdown(md);
		expect(blocks.map((b) => b.kind)).toEqual(['heading', 'paragraph', 'list', 'table']);
		const para = blocks[1];
		if (para.kind === 'paragraph') {
			expect(para.tokens.some((t) => t.kind === 'bold' && t.text === 'agua potable')).toBe(true);
			expect(para.tokens.some((t) => t.kind === 'code' && t.text === 'agg_pob_censada')).toBe(
				true
			);
		}
	});
});
