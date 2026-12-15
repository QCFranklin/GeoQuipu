<script lang="ts">
	import { page } from '$app/state';
	import type { ChatHistoryMessage, GeoLevel, TerritoryMatch } from '$lib/api/types';
	import { isValidGeoLevel, type HomeMapSyncPatch } from '$lib/sse/quipubot-actions';
	import { executePanelUiAction } from '$lib/sse/quipubot-panel-actions';
	import {
		streamQuipuBotTurn,
		type DisambiguationPrompt,
		type QuipuBotSseEvent
	} from '$lib/sse/quipubot-stream';
	import { applyUrlPatch, appUiState, parseUrlParams } from '$lib/state/url-state.svelte';
	import MessageList, { type QuipuBotMessage } from './MessageList.svelte';
	import QuipuBotStarterSection from './QuipuBotStarterSection.svelte';

	interface Props {
		embedded?: boolean;
		defaultMode?: 'simple' | 'technical';
		overrideDatasetId?: string;
		onMapSync?: (patch: HomeMapSyncPatch) => void;
	}

	type UserProfileOption =
		| 'general'
		| 'gestion_publica'
		| 'emprendedor'
		| 'periodista'
		| 'investigador';

	const USER_PROFILES: ReadonlyArray<{ id: UserProfileOption; label: string }> = [
		{ id: 'general', label: 'Ciudadanía general' },
		{ id: 'gestion_publica', label: 'Gestión pública' },
		{ id: 'emprendedor', label: 'Emprendimiento / comercio' },
		{ id: 'periodista', label: 'Periodismo / análisis' },
		{ id: 'investigador', label: 'Investigación académica' }
	];

	let {
		embedded = false,
		defaultMode = 'simple',
		overrideDatasetId,
		onMapSync
	}: Props = $props();

	const SIMPLE_STARTER_PROMPTS = [
		'¿Dónde falta más acceso a agua por red pública en Puno?',
		'Arma una ficha multidimensional 2017↔2025 de San Juan de Lurigancho.',
		'Compara el acceso a internet en San Juan de Lurigancho frente al país',
		'¿Cómo cambió la electricidad en viviendas entre 2017 y 2025?'
	] as const;

	const STARTER_PROMPTS = [
		'Compara el acceso a agua por red pública 2017 y 2025 en Puno',
		'Muéstrame la población censada por departamento en 2025',
		'Busca el territorio Magdalena en el Censo 2017',
		'¿Se puede comparar discapacidad entre 2017 y 2025?'
	] as const;

	let messages = $state<QuipuBotMessage[]>([]);
	let inputValue = $state('');
	let sessionId = $state<string | null>(null);
	let isStreaming = $state(false);
	let abortController = $state<AbortController | null>(null);
	let scrollContainer = $state<HTMLDivElement | null>(null);
	let modeOverride = $state<'simple' | 'technical' | null>(null);
	let userProfile = $state<UserProfileOption>('general');

	let currentPath = $derived(page.url.pathname as string);
	let viewportParams = $derived(parseUrlParams(page.url.searchParams, currentPath));
	let activeDatasetId = $derived(overrideDatasetId ?? viewportParams.dataset);
	let activeGeoId = $derived(appUiState.selectedGeoIds[0] ?? viewportParams.geo ?? null);
	let chatMode = $derived(modeOverride ?? defaultMode);
	let isSimpleMode = $derived(chatMode === 'simple');
	let activeStarterPrompts = $derived(isSimpleMode ? SIMPLE_STARTER_PROMPTS : STARTER_PROMPTS);

	$effect(() => {
		const len = messages.length;
		const lastText = messages[len - 1]?.content.length ?? 0;
		if (scrollContainer && (len > 0 || lastText > 0)) {
			scrollContainer.scrollTop = scrollContainer.scrollHeight;
		}
	});

	function updateAssistantMessage(
		messageId: string,
		updater: (current: QuipuBotMessage) => QuipuBotMessage
	): void {
		messages = messages.map((m) => (m.id === messageId ? updater(m) : m));
	}

	async function handleSseEvent(event: QuipuBotSseEvent, messageId: string): Promise<void> {
		if (event.type === 'tool_start') {
			updateAssistantMessage(messageId, (msg) => ({
				...msg,
				tools: [
					...(msg.tools ?? []),
					{
						tool_call_id: event.data.tool_call_id,
						tool: event.data.tool,
						status: 'running',
						args: event.data.args
					}
				]
			}));
			return;
		}
		if (event.type === 'tool_end') {
			updateAssistantMessage(messageId, (msg) => ({
				...msg,
				tools: (msg.tools ?? []).map((step) =>
					step.tool_call_id === event.data.tool_call_id
						? { ...step, status: event.data.blocked ? 'blocked' : 'done' }
						: step
				)
			}));
			return;
		}
		if (event.type === 'text_delta') {
			updateAssistantMessage(messageId, (msg) => ({
				...msg,
				content: `${msg.content}${event.data.delta}`
			}));
			return;
		}
		if (event.type === 'decision_card') {
			updateAssistantMessage(messageId, (msg) => ({
				...msg,
				decisionCards: [...(msg.decisionCards ?? []), event.data]
			}));
			return;
		}
		if (event.type === 'provenance') {
			updateAssistantMessage(messageId, (msg) => ({
				...msg,
				provenances: [...(msg.provenances ?? []), event.data]
			}));
			return;
		}
		if (event.type === 'ui_action') {
			await executePanelUiAction(event.data, {
				messageId,
				currentPath,
				searchParams: page.url.searchParams,
				defaultDataset: viewportParams.dataset,
				onMapSync,
				updateMessage: updateAssistantMessage
			});
			return;
		}
		if (event.type === 'error') {
			updateAssistantMessage(messageId, (msg) => ({ ...msg, streaming: false, error: event.data }));
			return;
		}
		if (event.type === 'done') {
			if (event.data.session_id) sessionId = event.data.session_id;
			updateAssistantMessage(messageId, (msg) => ({ ...msg, streaming: false }));
		}
	}

	async function sendMessage(rawPrompt: string): Promise<void> {
		const trimmed = rawPrompt.trim();
		if (!trimmed || isStreaming) return;

		const history: ChatHistoryMessage[] = messages
			.filter((m) => m.content.trim().length > 0)
			.slice(-8)
			.map((m) => ({ role: m.role, content: m.content }));

		const userId = `u-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
		const assistantId = `a-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;

		messages = [
			...messages,
			{ id: userId, role: 'user', content: trimmed },
			{
				id: assistantId,
				role: 'assistant',
				content: '',
				streaming: true,
				tools: [],
				decisionCards: [],
				provenances: [],
				uiActions: []
			}
		];
		inputValue = '';
		isStreaming = true;

		const controller = new AbortController();
		abortController = controller;

		try {
			await streamQuipuBotTurn(
				{
					message: trimmed,
					session_id: sessionId,
					history,
					dataset_id: activeDatasetId,
					active_geo_id: activeGeoId,
					audience_mode: chatMode,
					user_profile: userProfile
				},
				{ signal: controller.signal, onEvent: (evt) => handleSseEvent(evt, assistantId) }
			);
		} catch (err) {
			if (!controller.signal.aborted) {
				updateAssistantMessage(assistantId, (msg) => ({
					...msg,
					streaming: false,
					error: {
						code: 'CLIENT_STREAM_ERROR',
						message:
							err instanceof Error
								? err.message
								: 'No se pudo completar la conexión con QuipuBot.'
					}
				}));
			}
		} finally {
			updateAssistantMessage(assistantId, (msg) => ({ ...msg, streaming: false }));
			isStreaming = false;
			abortController = null;
		}
	}

	async function handleDisambiguationSelect(
		candidate: TerritoryMatch,
		prompt: DisambiguationPrompt
	): Promise<void> {
		appUiState.setSelection([candidate.geo_id]);
		if (currentPath === '/explorar' || currentPath === '/comparar' || currentPath === '/laboratorio') {
			const targetLevel: GeoLevel =
				candidate.geo_level === 'pais' || !isValidGeoLevel(candidate.geo_level)
					? 'departamento'
					: candidate.geo_level;
			await applyUrlPatch({ geo: candidate.geo_id, level: targetLevel }, { replace: true });
		}
		await sendMessage(
			`Me refiero exactamente a ${candidate.nombre} (${candidate.geo_id}, nivel ${candidate.geo_level}). Responde mi consulta sobre «${prompt.query}».`
		);
	}

	function stopStreaming(): void {
		abortController?.abort();
		isStreaming = false;
	}

	function resetConversation(): void {
		abortController?.abort();
		messages = [];
		sessionId = null;
		isStreaming = false;
	}

	function handleFormSubmit(event: SubmitEvent): void {
		event.preventDefault();
		void sendMessage(inputValue);
	}

	function handleTextareaKeydown(event: KeyboardEvent): void {
		if (event.key === 'Enter' && !event.shiftKey) {
			event.preventDefault();
			void sendMessage(inputValue);
		}
	}
</script>

<div class="flex h-full flex-col bg-slate-50/70">
	<div class="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3">
		<div>
			<div class="flex items-center gap-2">
				<span
					aria-hidden="true"
					class={`h-2 w-2 rounded-full ${isStreaming ? 'animate-pulse bg-amber-500' : 'bg-emerald-500'}`}
				></span>
				<h2 class="text-sm font-bold text-slate-900">QuipuBot</h2>
			</div>
			{#if isSimpleMode}
				<p class="text-[11px] text-slate-500">
					Pregunta con tus propias palabras sobre el Perú (Censos {activeDatasetId === 'censo_2025' ? '2025' : '2017'})
				</p>
			{:else}
				<p class="text-[11px] text-slate-500">
					Contexto: <code>{activeDatasetId}</code>
					{#if activeGeoId}
						· <code>{activeGeoId}</code>
					{/if}
				</p>
			{/if}
		</div>

		<div class="flex items-center gap-1.5 print:hidden">
			{#if isSimpleMode}
				<select
					bind:value={userProfile}
					aria-label="Perfil de lectura"
					class="hidden rounded border border-slate-300 bg-white px-1.5 py-1 text-[11px] font-medium text-slate-700 focus:border-teal-800 focus:outline-none sm:inline-block"
				>
					{#each USER_PROFILES as prof (prof.id)}
						<option value={prof.id}>{prof.label}</option>
					{/each}
				</select>
			{/if}
			<button
				type="button"
				onclick={() => (modeOverride = isSimpleMode ? 'technical' : 'simple')}
				class="rounded border border-slate-300 bg-white px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-teal-800"
			>
				{isSimpleMode ? 'Modo técnico' : 'Modo ciudadano'}
			</button>
			{#if messages.length > 0}
				<button
					type="button"
					onclick={resetConversation}
					class="rounded border border-slate-300 bg-white px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-teal-800"
				>
					Nueva
				</button>
			{/if}
			{#if !embedded}
				<button
					type="button"
					onclick={() => (appUiState.quipubotOpen = false)}
					aria-label="Cerrar panel de QuipuBot"
					class="rounded border border-slate-300 bg-white px-2 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-teal-800"
				>
					Cerrar
				</button>
			{/if}
		</div>
	</div>

	<div bind:this={scrollContainer} class="flex-1 space-y-4 overflow-y-auto p-3.5">
		{#if messages.length === 0}
			<QuipuBotStarterSection
				simpleMode={isSimpleMode}
				prompts={activeStarterPrompts}
				onSelectPrompt={(prompt) => void sendMessage(prompt)}
			/>
		{:else}
			<MessageList
				{messages}
				simpleMode={isSimpleMode}
				onSelectCandidate={handleDisambiguationSelect}
				onSelectFollowup={(fup) => void sendMessage(fup)}
			/>
		{/if}
	</div>

	<form
		onsubmit={handleFormSubmit}
		class="border-t border-slate-200 bg-white p-3"
		aria-label="Enviar consulta a QuipuBot"
	>
		<label for="quipubot-input" class="sr-only">Escribe una pregunta sobre datos del INEI</label>
		<textarea
			id="quipubot-input"
			bind:value={inputValue}
			onkeydown={handleTextareaKeydown}
			rows={2}
			disabled={isStreaming}
			placeholder={isSimpleMode
				? 'Ej. ¿Cuántas personas viven en Arequipa o qué regiones tienen más agua?'
				: 'Ej. Compara agua por red pública 2017 y 2025 en Puno…'}
			class="w-full resize-none rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-teal-800 focus:outline-none disabled:bg-slate-50"
		></textarea>
		<div class="mt-2 flex items-center justify-between gap-2">
			<span class="text-[10px] text-slate-500">
				{embedded ? 'Enter para enviar' : 'Enter para enviar · Esc para cerrar'}
			</span>
			{#if isStreaming}
				<button
					type="button"
					onclick={stopStreaming}
					class="rounded-md border border-rose-300 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-900 hover:bg-rose-100"
				>
					Detener
				</button>
			{:else}
				<button
					type="submit"
					disabled={!inputValue.trim()}
					class="rounded-md bg-teal-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-teal-800 disabled:cursor-not-allowed disabled:opacity-50"
				>
					Enviar
				</button>
			{/if}
		</div>
	</form>
</div>
