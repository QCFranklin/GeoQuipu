import { goto } from '$app/navigation';
import { resolve } from '$app/paths';
import {
	isValidGeoLevel,
	parseCandidateArray,
	parseChartPayload,
	type HomeMapSyncPatch
} from '$lib/sse/quipubot-actions';
import type { DisambiguationPrompt, SseUiActionData } from '$lib/sse/quipubot-stream';
import type { QuipuBotMessage } from '$lib/components/quipubot/MessageList.svelte';
import {
	applyUrlPatch,
	appUiState,
	buildModeHref,
	buildTerritoryHref,
	type InternalResolveTarget,
	type UrlAppParams
} from '$lib/state/url-state.svelte';

export interface PanelActionContext {
	messageId: string;
	currentPath: string;
	searchParams: URLSearchParams;
	defaultDataset: string;
	onMapSync?: (patch: HomeMapSyncPatch) => void;
	updateMessage: (messageId: string, updater: (current: QuipuBotMessage) => QuipuBotMessage) => void;
}

export async function executePanelUiAction(
	action: SseUiActionData,
	ctx: PanelActionContext
): Promise<void> {
	const { payload } = action;
	const { messageId, currentPath, searchParams, defaultDataset, onMapSync, updateMessage } = ctx;

	if (action.type === 'update_map') {
		const harmonized = Boolean(payload.harmonized);
		const datasetA = typeof payload.dataset_a === 'string' ? payload.dataset_a : undefined;
		const datasetB = typeof payload.dataset_b === 'string' ? payload.dataset_b : undefined;
		const focusGeoId =
			typeof payload.focus_geo_id === 'string' && payload.focus_geo_id
				? payload.focus_geo_id
				: null;
		const patch: Partial<UrlAppParams> = {};
		if (datasetA ?? (typeof payload.dataset_id === 'string' ? payload.dataset_id : undefined)) {
			patch.dataset = datasetA ?? String(payload.dataset_id);
		}
		if (datasetB) patch.compare = datasetB;
		if (typeof payload.metric_id === 'string') patch.metric = payload.metric_id;
		if (isValidGeoLevel(payload.geo_level)) patch.level = payload.geo_level;
		if ('parent_geo_id' in payload) {
			patch.geo =
				typeof payload.parent_geo_id === 'string' && payload.parent_geo_id
					? payload.parent_geo_id
					: null;
		}
		if (focusGeoId) appUiState.setSelection([focusGeoId]);

		const wantsCompare = harmonized || Boolean(datasetA && datasetB);
		if (onMapSync) {
			onMapSync({
				dataset: patch.dataset,
				compare: wantsCompare ? (patch.compare ?? 'censo_2025') : null,
				metric: patch.metric,
				level: patch.level,
				geo: patch.geo,
				focusGeoId
			});
			updateMessage(messageId, (msg) => ({
				...msg,
				uiActions: [
					...(msg.uiActions ?? []),
					{
						type: 'update_map',
						summary: wantsCompare
							? `Mapa actualizado (${patch.metric ?? 'comparación'})`
							: `Mapa actualizado (${patch.metric ?? patch.dataset ?? 'vista'})`
					}
				]
			}));
			return;
		}

		const targetRoute = wantsCompare
			? '/comparar'
			: currentPath === '/explorar' || currentPath === '/laboratorio'
				? currentPath
				: '/explorar';

		const targetHref = buildModeHref(targetRoute, patch, searchParams);
		if (currentPath === targetRoute) {
			await applyUrlPatch(patch, { replace: true });
		} else {
			await goto(resolve(targetHref as InternalResolveTarget), { replaceState: true });
		}

		updateMessage(messageId, (msg) => ({
			...msg,
			uiActions: [
				...(msg.uiActions ?? []),
				{
					type: 'update_map',
					summary: wantsCompare
						? `Comparador actualizado (${patch.metric ?? 'serie armonizada'})`
						: `Mapa sincronizado (${patch.metric ?? patch.dataset ?? 'vista'})`,
					href: targetHref
				}
			]
		}));
		return;
	}

	if (action.type === 'open_profile') {
		const gid = typeof payload.geo_id === 'string' ? payload.geo_id : '';
		if (!gid) return;
		const profileHref = buildTerritoryHref(gid);
		updateMessage(messageId, (msg) => ({
			...msg,
			uiActions: [
				...(msg.uiActions ?? []),
				{ type: 'open_profile', summary: `Abrir ficha ${gid}`, href: profileHref }
			]
		}));
		await goto(resolve(profileHref as InternalResolveTarget));
		return;
	}

	if (action.type === 'navigate_to') {
		const rawRoute =
			typeof payload.path === 'string'
				? payload.path
				: typeof payload.route === 'string'
					? payload.route
					: '';
		if (
			rawRoute.startsWith('/explorar') ||
			rawRoute.startsWith('/comparar') ||
			rawRoute.startsWith('/laboratorio') ||
			rawRoute.startsWith('/metodologia') ||
			rawRoute.startsWith('/acerca') ||
			rawRoute.startsWith('/territorio/')
		) {
			updateMessage(messageId, (msg) => ({
				...msg,
				uiActions: [
					...(msg.uiActions ?? []),
					{ type: 'navigate_to', summary: `Navegar a ${rawRoute}`, href: rawRoute }
				]
			}));
			await goto(resolve(rawRoute as InternalResolveTarget));
		}
		return;
	}

	if (action.type === 'render_chart') {
		const chartData = parseChartPayload(payload);
		if (chartData) {
			appUiState.activeChartPayload = chartData;
			updateMessage(messageId, (msg) => ({
				...msg,
				chartPreview: chartData,
				uiActions: [
					...(msg.uiActions ?? []),
					{ type: 'render_chart', summary: `Gráfico: ${chartData.title}` }
				]
			}));
			return;
		}
		const op = typeof payload.operation === 'string' ? payload.operation : 'análisis';
		const labHref = buildModeHref(
			'/laboratorio',
			{
				dataset: typeof payload.dataset_id === 'string' ? payload.dataset_id : undefined,
				metric: typeof payload.metric_id === 'string' ? payload.metric_id : undefined,
				level: isValidGeoLevel(payload.geo_level) ? payload.geo_level : undefined,
				geo: typeof payload.parent_geo_id === 'string' ? payload.parent_geo_id : undefined
			},
			searchParams
		);
		updateMessage(messageId, (msg) => ({
			...msg,
			uiActions: [
				...(msg.uiActions ?? []),
				{ type: 'render_chart', summary: `Abrir ${op} en Laboratorio`, href: labHref }
			]
		}));
		return;
	}

	if (action.type === 'open_table') {
		if (typeof document !== 'undefined') {
			document.querySelector('table')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
		}
		updateMessage(messageId, (msg) => ({
			...msg,
			uiActions: [...(msg.uiActions ?? []), { type: 'open_table', summary: 'Tabla sincronizada' }]
		}));
		return;
	}

	if (action.type === 'disambiguate_territory') {
		const candidates = parseCandidateArray(payload.candidates);
		if (candidates.length === 0) return;
		const prompt: DisambiguationPrompt = {
			query: String(payload.query ?? ''),
			dataset_id: String(payload.dataset_id ?? defaultDataset),
			candidates
		};
		updateMessage(messageId, (msg) => ({ ...msg, disambiguation: prompt }));
	}
}
