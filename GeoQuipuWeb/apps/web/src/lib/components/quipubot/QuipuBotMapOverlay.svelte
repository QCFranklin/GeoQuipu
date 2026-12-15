<script lang="ts">
	import type { TerritoryMatch } from '$lib/api/types';
	import {
		buildMapSyncPatch,
		parseCandidateArray,
		parseSchemaPayload,
		type HomeMapSyncPatch,
		type VisualSchemaResult
	} from '$lib/sse/quipubot-actions';
	import {
		streamQuipuBotTurn,
		type DisambiguationPrompt,
		type QuipuBotSseEvent,
		type SseErrorData,
		type SseUiActionData
	} from '$lib/sse/quipubot-stream';
	import { appUiState } from '$lib/state/url-state.svelte';

	interface Props {
		datasetId: string;
		activeGeoId?: string | null;
		hasActiveQuery?: boolean;
		starterPrompts?: ReadonlyArray<string>;
		onMapSync: (patch: HomeMapSyncPatch) => void;
		onSchemaChange: (schema: VisualSchemaResult | null) => void;
		onHeadline?: (text: string | null) => void;
	}

	let {
		datasetId,
		activeGeoId = null,
		hasActiveQuery = false,
		starterPrompts = [],
		onMapSync,
		onSchemaChange,
		onHeadline
	}: Props = $props();

	let inputValue = $state('');
	let sessionId = $state<string | null>(null);
	let isStreaming = $state(false);
	let abortController = $state<AbortController | null>(null);
	let statusNotice = $state<string | null>(null);
	let errorNotice = $state<SseErrorData | null>(null);
	let disambiguation = $state<DisambiguationPrompt | null>(null);
	let hasBlockedNotice = $state(false);
	let bufferedNoticeText = $state('');

	function handleUiAction(action: SseUiActionData): void {
		const payload = action.payload;

		if (action.type === 'update_map') {
			const syncPatch = buildMapSyncPatch(payload);
			if (syncPatch.focusGeoId) {
				appUiState.setSelection([syncPatch.focusGeoId]);
			}
			onMapSync(syncPatch);
			return;
		}

		if (action.type === 'render_chart') {
			const schema = parseSchemaPayload(payload);
			if (schema) {
				appUiState.activeChartPayload = schema;
				onSchemaChange(schema);
			}
			return;
		}

		if (action.type === 'disambiguate_territory') {
			const candidates = parseCandidateArray(payload.candidates);
			if (candidates.length === 0) return;
			disambiguation = {
				query: String(payload.query ?? ''),
				dataset_id: String(payload.dataset_id ?? datasetId),
				candidates
			};
		}
	}

	function handleSseEvent(event: QuipuBotSseEvent): void {
		if (event.type === 'tool_start') {
			statusNotice = 'Consultando datos oficiales del INEI para el mapa…';
			return;
		}
		if (event.type === 'tool_end') {
			if (event.data.blocked) {
				hasBlockedNotice = true;
			}
			return;
		}
		if (event.type === 'ui_action') {
			handleUiAction(event.data);
			return;
		}
		if (event.type === 'text_delta') {
			bufferedNoticeText = `${bufferedNoticeText}${event.data.delta}`;
			return;
		}
		if (event.type === 'error') {
			errorNotice = event.data;
			isStreaming = false;
			return;
		}
		if (event.type === 'done') {
			if (event.data.session_id) {
				sessionId = event.data.session_id;
			}
			isStreaming = false;
			if (hasBlockedNotice && bufferedNoticeText.trim()) {
				statusNotice = bufferedNoticeText.trim();
				onHeadline?.(null);
			} else {
				const cleanLine = bufferedNoticeText.trim().split('\n')[0]?.trim() || null;
				onHeadline?.(cleanLine);
				if (!disambiguation && !errorNotice) {
					statusNotice = null;
				}
			}
		}
	}

	async function askVisualQuery(rawPrompt: string): Promise<void> {
		const trimmed = rawPrompt.trim();
		if (!trimmed || isStreaming) return;

		inputValue = '';
		errorNotice = null;
		disambiguation = null;
		hasBlockedNotice = false;
		bufferedNoticeText = '';
		statusNotice = 'Actualizando mapa y esquemas…';
		isStreaming = true;

		const controller = new AbortController();
		abortController = controller;

		try {
			await streamQuipuBotTurn(
				{
					message: trimmed,
					session_id: sessionId,
					history: [],
					dataset_id: datasetId,
					active_geo_id: activeGeoId,
					response_mode: 'visual'
				},
				{
					signal: controller.signal,
					onEvent: handleSseEvent
				}
			);
		} catch (err) {
			if (!controller.signal.aborted) {
				errorNotice = {
					code: 'CLIENT_STREAM_ERROR',
					message:
						err instanceof Error
							? err.message
							: 'No se pudo completar la consulta con QuipuBot.'
				};
				statusNotice = null;
			}
		} finally {
			isStreaming = false;
			abortController = null;
		}
	}

	async function handleSelectDisambiguation(cand: TerritoryMatch): Promise<void> {
		const queryText = disambiguation?.query ?? cand.nombre;
		disambiguation = null;
		appUiState.setSelection([cand.geo_id]);
		await askVisualQuery(
			`Para ${cand.nombre} (${cand.geo_id}, nivel ${cand.geo_level}), actualiza el mapa sobre «${queryText}».`
		);
	}

	function stopQuery(): void {
		abortController?.abort();
		isStreaming = false;
		statusNotice = null;
	}

	function handleSubmit(event: SubmitEvent): void {
		event.preventDefault();
		void askVisualQuery(inputValue);
	}
</script>

<div class="pointer-events-none flex w-full max-w-2xl flex-col gap-2">
	{#if disambiguation && disambiguation.candidates.length > 0}
		<div
			role="group"
			aria-label="Seleccionar territorio exacto"
			class="pointer-events-auto rounded-xl border border-amber-300 bg-white/98 p-3 text-xs shadow-xl backdrop-blur"
		>
			<div class="flex items-center justify-between gap-2">
				<p class="font-semibold text-amber-950">
					Hay varios lugares llamados «{disambiguation.query}». Elige uno para verlo en el mapa:
				</p>
				<button
					type="button"
					onclick={() => (disambiguation = null)}
					class="rounded px-1.5 py-0.5 text-[11px] font-medium text-slate-500 hover:bg-slate-100"
				>
					Cerrar
				</button>
			</div>
			<div class="mt-2 flex flex-wrap gap-1.5">
				{#each disambiguation.candidates.slice(0, 6) as cand (cand.geo_id)}
					<button
						type="button"
						onclick={() => void handleSelectDisambiguation(cand)}
						class="rounded-lg border border-amber-200 bg-amber-50/70 px-2.5 py-1.5 text-left text-[11px] font-medium text-slate-900 hover:border-[#0E4F5A] hover:bg-teal-50"
					>
						<span class="font-bold">{cand.nombre}</span>
						{#if cand.nombre_dpto || cand.nombre_prov}
							<span class="text-slate-600">
								· {[cand.nombre_prov, cand.nombre_dpto].filter(Boolean).join(', ')}
							</span>
						{/if}
					</button>
				{/each}
			</div>
		</div>
	{/if}

	{#if errorNotice}
		<div
			role="alert"
			class="pointer-events-auto flex items-start justify-between gap-2 rounded-xl border border-rose-300 bg-white/98 px-3.5 py-2.5 text-xs text-rose-900 shadow-xl backdrop-blur"
		>
			<p>{errorNotice.message}</p>
			<button
				type="button"
				onclick={() => (errorNotice = null)}
				class="shrink-0 text-[11px] font-semibold text-rose-700 hover:underline"
			>
				Cerrar
			</button>
		</div>
	{:else if statusNotice}
		<div
			role="status"
			class="pointer-events-auto flex items-center justify-between gap-2 rounded-xl border border-teal-200 bg-white/95 px-3.5 py-2 text-xs text-slate-800 shadow-lg backdrop-blur"
		>
			<div class="flex items-center gap-2">
				{#if isStreaming}
					<span class="h-2 w-2 animate-pulse rounded-full bg-amber-500"></span>
				{/if}
				<span>{statusNotice}</span>
			</div>
			{#if !isStreaming}
				<button
					type="button"
					onclick={() => (statusNotice = null)}
					class="shrink-0 text-[11px] font-semibold text-teal-900 hover:underline"
				>
					Cerrar
				</button>
			{/if}
		</div>
	{/if}

	{#if !hasActiveQuery && !isStreaming && !disambiguation && !statusNotice && starterPrompts.length > 0}
		<div
			class="pointer-events-auto flex flex-wrap items-center justify-center gap-1.5"
			aria-label="Ejemplos de consulta"
		>
			{#each starterPrompts as example (example)}
				<button
					type="button"
					onclick={() => void askVisualQuery(example)}
					class="rounded-full border border-slate-300/90 bg-white/92 px-3 py-1 text-[11px] font-medium text-slate-700 shadow-xs backdrop-blur transition-colors hover:border-[#0E4F5A] hover:bg-teal-50 hover:text-[#0E4F5A]"
				>
					{example}
				</button>
			{/each}
		</div>
	{/if}

	<form
		onsubmit={handleSubmit}
		aria-label="Consultar a QuipuBot sobre el mapa"
		class="pointer-events-auto flex items-center gap-2 rounded-2xl border border-slate-300 bg-white/98 p-1.5 pl-4 shadow-2xl backdrop-blur"
	>
		<span
			aria-hidden="true"
			class={`h-2.5 w-2.5 shrink-0 rounded-full ${isStreaming ? 'animate-pulse bg-amber-500' : 'bg-emerald-500'}`}
		></span>
		<label for="quipubot-map-prompt" class="sr-only">
			Pregunta a QuipuBot en lenguaje natural
		</label>
		<input
			id="quipubot-map-prompt"
			type="text"
			bind:value={inputValue}
			disabled={isStreaming}
			placeholder="Pregunta en lenguaje natural (ej. Población de Cusco, Agua en distritos de Puno, Miraflores)…"
			class="min-w-0 flex-1 bg-transparent py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:outline-none sm:text-sm"
		/>
		{#if isStreaming}
			<button
				type="button"
				onclick={stopQuery}
				class="shrink-0 rounded-xl border border-rose-300 bg-rose-50 px-3.5 py-2 text-xs font-semibold text-rose-900 hover:bg-rose-100"
			>
				Detener
			</button>
		{:else}
			<button
				type="submit"
				disabled={!inputValue.trim()}
				class="shrink-0 rounded-xl bg-[#0E4F5A] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-teal-900 disabled:cursor-not-allowed disabled:opacity-50"
			>
				Consultar
			</button>
		{/if}
	</form>
</div>
