import type { AnalysisProvenance, ChatStreamRequest, TerritoryMatch } from '$lib/api/types';

export type UiActionType =
	| 'update_map'
	| 'render_chart'
	| 'open_table'
	| 'navigate_to'
	| 'open_profile'
	| 'disambiguate_territory';

export interface SseToolStartData {
	tool_call_id: string;
	tool: string;
	args?: Record<string, unknown>;
}

export interface SseToolEndData {
	tool_call_id: string;
	tool: string;
	blocked?: boolean;
}

export interface SseUiActionData {
	type: UiActionType;
	payload: Record<string, unknown>;
}

export interface SseTextDeltaData {
	delta: string;
}

export interface SseErrorData {
	code: string;
	message: string;
}

export interface SseDoneData {
	session_id?: string;
	status?: 'ok' | 'error';
	tools_called?: string[];
	latency_ms?: number;
	tokens_in?: number | null;
	tokens_out?: number | null;
}

export type DecisionTrustLevel = 'alta' | 'media' | 'precaucion';

export interface DecisionCardData {
	headline: string;
	meaning_plain: string;
	trust_level: DecisionTrustLevel;
	badge_label: string;
	caveats: string[];
	followups: string[];
	source_tool?: string;
	dataset_id?: string;
	metric_id?: string | null;
	focus_geo_id?: string | null;
}

export type QuipuBotSseEvent =
	| { type: 'tool_start'; data: SseToolStartData }
	| { type: 'tool_end'; data: SseToolEndData }
	| { type: 'ui_action'; data: SseUiActionData }
	| { type: 'text_delta'; data: SseTextDeltaData }
	| { type: 'decision_card'; data: DecisionCardData }
	| { type: 'provenance'; data: AnalysisProvenance }
	| { type: 'error'; data: SseErrorData }
	| { type: 'done'; data: SseDoneData };

export interface DisambiguationPrompt {
	query: string;
	dataset_id: string;
	candidates: TerritoryMatch[];
}

export interface StreamQuipuBotOptions {
	endpoint?: string;
	fetchFn?: typeof fetch;
	signal?: AbortSignal;
	onEvent: (event: QuipuBotSseEvent) => void | Promise<void>;
}

const KNOWN_UI_ACTIONS: ReadonlySet<string> = new Set([
	'update_map',
	'render_chart',
	'open_table',
	'navigate_to',
	'open_profile',
	'disambiguate_territory'
]);

/**
 * Parsea un bloque SSE completo (separado por línea en blanco) en un evento tipado.
 */
export function parseSseFrame(rawBlock: string): QuipuBotSseEvent | null {
	const normalized = rawBlock.replace(/\r\n/g, '\n').trim();
	if (!normalized) return null;

	let eventName = 'message';
	const dataLines: string[] = [];

	for (const line of normalized.split('\n')) {
		if (!line || line.startsWith(':')) continue;
		const colonIdx = line.indexOf(':');
		const field = colonIdx === -1 ? line : line.slice(0, colonIdx);
		let value = colonIdx === -1 ? '' : line.slice(colonIdx + 1);
		if (value.startsWith(' ')) {
			value = value.slice(1);
		}
		if (field === 'event') {
			eventName = value.trim();
		} else if (field === 'data') {
			dataLines.push(value);
		}
	}

	if (dataLines.length === 0) return null;
	const rawData = dataLines.join('\n');

	let parsed: Record<string, unknown>;
	try {
		const json = JSON.parse(rawData) as unknown;
		if (!json || typeof json !== 'object' || Array.isArray(json)) {
			if (eventName === 'text_delta' || eventName === 'token') {
				return { type: 'text_delta', data: { delta: String(json ?? rawData) } };
			}
			return null;
		}
		parsed = json as Record<string, unknown>;
	} catch {
		if (eventName === 'text_delta' || eventName === 'token') {
			return { type: 'text_delta', data: { delta: rawData } };
		}
		return null;
	}

	if (eventName === 'tool_start') {
		return {
			type: 'tool_start',
			data: {
				tool_call_id: String(parsed.tool_call_id ?? ''),
				tool: String(parsed.tool ?? ''),
				args:
					parsed.args && typeof parsed.args === 'object' && !Array.isArray(parsed.args)
						? (parsed.args as Record<string, unknown>)
						: undefined
			}
		};
	}

	if (eventName === 'tool_end') {
		return {
			type: 'tool_end',
			data: {
				tool_call_id: String(parsed.tool_call_id ?? ''),
				tool: String(parsed.tool ?? ''),
				blocked: Boolean(parsed.blocked)
			}
		};
	}

	if (eventName === 'ui_action') {
		const actionType = String(parsed.type ?? '');
		if (!KNOWN_UI_ACTIONS.has(actionType)) return null;
		const payload =
			parsed.payload && typeof parsed.payload === 'object' && !Array.isArray(parsed.payload)
				? (parsed.payload as Record<string, unknown>)
				: {};
		return {
			type: 'ui_action',
			data: {
				type: actionType as UiActionType,
				payload
			}
		};
	}

	if (eventName === 'text_delta' || eventName === 'token') {
		const delta =
			typeof parsed.delta === 'string'
				? parsed.delta
				: typeof parsed.token === 'string'
					? parsed.token
					: typeof parsed.content === 'string'
						? parsed.content
						: '';
		return { type: 'text_delta', data: { delta } };
	}

	if (eventName === 'decision_card') {
		const rawTrust = String(parsed.trust_level ?? 'media');
		const trustLevel: DecisionTrustLevel =
			rawTrust === 'alta' || rawTrust === 'precaucion' ? rawTrust : 'media';
		return {
			type: 'decision_card',
			data: {
				headline: String(parsed.headline ?? ''),
				meaning_plain: String(parsed.meaning_plain ?? ''),
				trust_level: trustLevel,
				badge_label: String(parsed.badge_label ?? 'Dato oficial INEI'),
				caveats: Array.isArray(parsed.caveats) ? parsed.caveats.map(String) : [],
				followups: Array.isArray(parsed.followups) ? parsed.followups.map(String) : [],
				source_tool: typeof parsed.source_tool === 'string' ? parsed.source_tool : undefined,
				dataset_id: typeof parsed.dataset_id === 'string' ? parsed.dataset_id : undefined,
				metric_id: typeof parsed.metric_id === 'string' ? parsed.metric_id : null,
				focus_geo_id: typeof parsed.focus_geo_id === 'string' ? parsed.focus_geo_id : null
			}
		};
	}

	if (eventName === 'provenance') {
		return {
			type: 'provenance',
			data: parsed as unknown as AnalysisProvenance
		};
	}

	if (eventName === 'error') {
		return {
			type: 'error',
			data: {
				code: String(parsed.code ?? 'STREAM_ERROR'),
				message: String(parsed.message ?? 'Error inesperado al consultar a QuipuBot.')
			}
		};
	}

	if (eventName === 'done') {
		return {
			type: 'done',
			data: {
				session_id: typeof parsed.session_id === 'string' ? parsed.session_id : undefined,
				status: parsed.status === 'error' ? 'error' : 'ok',
				tools_called: Array.isArray(parsed.tools_called)
					? parsed.tools_called.map(String)
					: undefined,
				latency_ms: typeof parsed.latency_ms === 'number' ? parsed.latency_ms : undefined,
				tokens_in: typeof parsed.tokens_in === 'number' ? parsed.tokens_in : null,
				tokens_out: typeof parsed.tokens_out === 'number' ? parsed.tokens_out : null
			}
		};
	}

	return null;
}

/**
 * Decodifica un `ReadableStream<Uint8Array>` en formato Server-Sent Events (SSE).
 */
export async function* parseSseStream(
	stream: ReadableStream<Uint8Array>,
	signal?: AbortSignal
): AsyncGenerator<QuipuBotSseEvent> {
	const reader = stream.getReader();
	const decoder = new TextDecoder('utf-8');
	let buffer = '';

	const findDelimiter = (text: string): { index: number; length: number } | null => {
		const lfIdx = text.indexOf('\n\n');
		const crlfIdx = text.indexOf('\r\n\r\n');
		if (lfIdx === -1 && crlfIdx === -1) return null;
		if (lfIdx !== -1 && (crlfIdx === -1 || lfIdx < crlfIdx)) {
			return { index: lfIdx, length: 2 };
		}
		return { index: crlfIdx, length: 4 };
	};

	try {
		while (true) {
			if (signal?.aborted) break;
			const { value, done } = await reader.read();
			if (done) {
				buffer += decoder.decode();
				break;
			}
			buffer += decoder.decode(value, { stream: true });

			let sep = findDelimiter(buffer);
			while (sep) {
				const frame = buffer.slice(0, sep.index);
				buffer = buffer.slice(sep.index + sep.length);
				const evt = parseSseFrame(frame);
				if (evt) yield evt;
				sep = findDelimiter(buffer);
			}
		}

		if (buffer.trim()) {
			const tail = parseSseFrame(buffer);
			if (tail) yield tail;
		}
	} finally {
		reader.releaseLock();
	}
}

/**
 * Ejecuta un turno conversacional contra `POST /api/v1/chat/stream`.
 */
export async function streamQuipuBotTurn(
	request: ChatStreamRequest,
	options: StreamQuipuBotOptions
): Promise<void> {
	const endpoint = options.endpoint ?? '/api/v1/chat/stream';
	const fetchFn = options.fetchFn ?? fetch;

	const response = await fetchFn(endpoint, {
		method: 'POST',
		headers: {
			'Content-Type': 'application/json',
			Accept: 'text/event-stream'
		},
		body: JSON.stringify(request),
		signal: options.signal
	});

	if (!response.ok) {
		let code = `HTTP_${response.status}`;
		let message = `El servidor respondió con estado ${response.status}.`;
		try {
			const errJson = (await response.json()) as {
				detail?: { code?: string; message?: string } | string;
			};
			if (typeof errJson.detail === 'string') {
				message = errJson.detail;
			} else if (errJson.detail && typeof errJson.detail === 'object') {
				if (errJson.detail.code) code = errJson.detail.code;
				if (errJson.detail.message) message = errJson.detail.message;
			}
		} catch {
			// Mantiene mensaje HTTP genérico si el cuerpo no es JSON válido.
		}
		await options.onEvent({ type: 'error', data: { code, message } });
		return;
	}

	if (!response.body) {
		await options.onEvent({
			type: 'error',
			data: {
				code: 'EMPTY_STREAM',
				message: 'El flujo SSE de QuipuBot no devolvió cuerpo legible.'
			}
		});
		return;
	}

	for await (const evt of parseSseStream(response.body, options.signal)) {
		await options.onEvent(evt);
	}
}
