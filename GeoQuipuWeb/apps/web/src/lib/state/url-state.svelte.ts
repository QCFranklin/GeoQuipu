import { goto } from '$app/navigation';
import { resolve } from '$app/paths';
import { SvelteURL } from 'svelte/reactivity';
import type { AnalysisProvenance } from '$lib/api/types';
import type { PaletteId } from '$lib/color/scales';
import {
	buildModeHref,
	type ClassificationMethod,
	type CrosswalkMode,
	type QuipuBotChartPayload,
	type UrlAppParams
} from '$lib/state/url-params';

export {
	buildModeHref,
	buildTerritoryHref,
	fromTerritorySlug,
	parseUrlParams,
	toTerritorySlug,
	VALID_DATASETS,
	VALID_LEVELS,
	DEFAULT_DATASET_ID,
	DEFAULT_LEVEL,
	DEFAULT_METRIC_ID
} from '$lib/state/url-params';
export type { ClassificationMethod, CrosswalkMode, QuipuBotChartPayload, UrlAppParams } from '$lib/state/url-params';

export type InternalResolveTarget = '/';

export function resolveHref(href: string): string {
	return (resolve as (target: string) => string)(href);
}

/**
 * Actualiza los parámetros URL actuales en cliente manteniendo foco y propagando `page.url`.
 */
export async function applyUrlPatch(
	patch: Partial<UrlAppParams>,
	options: { replace?: boolean } = { replace: true }
): Promise<void> {
	if (typeof window === 'undefined') return;
	const url = new SvelteURL(window.location.href);
	const nextHref = buildModeHref(url.pathname, patch, url.search);
	if (nextHref === `${url.pathname}${url.search}`) return;

	const resolvedTarget = resolve(nextHref as InternalResolveTarget);
	await goto(resolvedTarget, {
		keepFocus: true,
		noScroll: true,
		replaceState: options.replace !== false
	});
}

class GeoQuipuUiState {
	quipubotOpen = $state(false);
	selectedGeoIds = $state<string[]>([]);
	hoveredGeoId = $state<string | null>(null);
	classification = $state<ClassificationMethod>('quantiles');
	palette = $state<PaletteId>('viridis');
	nClasses = $state(5);
	crosswalkMode = $state<CrosswalkMode>('fronteras_constantes');
	activeProvenance = $state<AnalysisProvenance | null>(null);
	activeChartPayload = $state<QuipuBotChartPayload | null>(null);

	toggleQuipuBot(): void {
		this.quipubotOpen = !this.quipubotOpen;
	}

	setSelection(geoIds: string[]): void {
		this.selectedGeoIds = Array.from(new Set(geoIds));
	}

	toggleGeoSelection(geoId: string, multi = false): void {
		if (!multi) {
			if (this.selectedGeoIds.length === 1 && this.selectedGeoIds[0] === geoId) {
				this.selectedGeoIds = [];
			} else {
				this.selectedGeoIds = [geoId];
			}
			return;
		}
		if (this.selectedGeoIds.includes(geoId)) {
			this.selectedGeoIds = this.selectedGeoIds.filter((id) => id !== geoId);
		} else {
			this.selectedGeoIds = [...this.selectedGeoIds, geoId];
		}
	}

	clearSelection(): void {
		this.selectedGeoIds = [];
	}
}

export const appUiState = new GeoQuipuUiState();
