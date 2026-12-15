import type { GeoQuipuApiClient } from '$lib/api';
import type { GeoLevel } from '$lib/api/types';
import { formatGeoLevelLabel } from '$lib/format';
import type { HomeMapSyncPatch } from '$lib/sse/quipubot-actions';
import {
	buildFilterPrefixForScope,
	isSubdistritalLevel,
	resolveDoubleClickDrill
} from '$lib/territory/hierarchy';

export interface HomeHierarchyStatePatch {
	homeIsPaisScope: boolean;
	homeLevel: GeoLevel;
	homeParentGeoId: string | null;
	homeIsolatedGeoId: string | null;
	homeFilterPrefix: string | null;
	homeFocusGeoId: string | null;
	homeFocusBbox: readonly [number, number, number, number] | null;
	homeFocusCenter: readonly [number, number] | null;
	homeFocusContext: HomeMapSyncPatch['focusContext'];
	homeLabelPoints: Record<string, readonly [number, number]> | null;
	homeTerritoryCounts: HomeMapSyncPatch['territoryCounts'];
	homeCameraOverride: { center: [number, number]; zoom: number } | null;
	activeQueryLabel: string;
	selectedGeoIds: string[];
	openHeroGeoId: string | null;
}

export async function computeHomeScopeTransition(params: {
	api: GeoQuipuApiClient;
	targetGeoId: string | null;
	targetLevel: GeoLevel;
	datasetId: 'censo_2025' | 'censo_2017';
	topicTitle: string;
}): Promise<HomeHierarchyStatePatch> {
	const { api, targetGeoId, targetLevel, datasetId, topicTitle } = params;
	const isPais = targetLevel === 'pais';
	const mapLevel: GeoLevel = isPais ? 'departamento' : targetLevel;

	if (!targetGeoId || targetGeoId === 'pais:PER') {
		return {
			homeIsPaisScope: isPais,
			homeLevel: mapLevel,
			homeParentGeoId: null,
			homeIsolatedGeoId: null,
			homeFilterPrefix: null,
			homeFocusGeoId: null,
			homeFocusBbox: null,
			homeFocusCenter: null,
			homeFocusContext: null,
			homeLabelPoints: null,
			homeTerritoryCounts: null,
			homeCameraOverride: { center: [-74.85, -9.2], zoom: 4.65 },
			activeQueryLabel: `${topicTitle} · Perú (${formatGeoLevelLabel(targetLevel)})`,
			selectedGeoIds: [],
			openHeroGeoId: null
		};
	}

	const res = await resolveDoubleClickDrill({
		api,
		clickedGeoId: targetGeoId,
		datasetId,
		targetSubLevel: mapLevel
	});
	const keepDistSingle = res.clickedLevel === 'distrito' && !isSubdistritalLevel(mapLevel);
	const nextParent = keepDistSingle ? res.nextParentGeoId : res.clickedGeoId;
	const nextIsolated = keepDistSingle ? res.clickedGeoId : null;
	const nextPrefix =
		keepDistSingle || isSubdistritalLevel(mapLevel)
			? null
			: buildFilterPrefixForScope(res.clickedGeoId, mapLevel);

	return {
		homeIsPaisScope: isPais,
		homeLevel: mapLevel,
		homeParentGeoId: nextParent,
		homeIsolatedGeoId: nextIsolated,
		homeFilterPrefix: nextPrefix,
		homeFocusGeoId: res.clickedGeoId,
		homeFocusBbox: res.focusBbox,
		homeFocusCenter: res.focusCenter,
		homeFocusContext: {
			geo_id: res.clickedGeoId,
			nombre: res.profile.territory.nombre,
			geo_level: res.profile.territory.geo_level,
			nombre_prov: res.profile.territory.nombre_prov,
			nombre_dpto: res.profile.territory.nombre_dpto
		},
		homeLabelPoints: res.labelPoints,
		homeTerritoryCounts: res.profile.official_counts,
		homeCameraOverride: null,
		activeQueryLabel: `${topicTitle} · ${res.profile.territory.nombre} (${formatGeoLevelLabel(targetLevel)})`,
		selectedGeoIds: [res.clickedGeoId],
		openHeroGeoId: null
	};
}

export async function computeHomeDoubleClickPatch(params: {
	api: GeoQuipuApiClient;
	clickedGeoId: string;
	datasetId: 'censo_2025' | 'censo_2017';
	topicTitle: string;
}): Promise<HomeHierarchyStatePatch> {
	const { api, clickedGeoId, datasetId, topicTitle } = params;
	const res = await resolveDoubleClickDrill({ api, clickedGeoId, datasetId });
	return {
		homeIsPaisScope: false,
		homeLevel: res.nextLevel,
		homeParentGeoId: res.nextParentGeoId,
		homeIsolatedGeoId: res.isolatedGeoId,
		homeFilterPrefix: res.filterPrefix,
		homeFocusGeoId: res.clickedGeoId,
		homeFocusBbox: res.focusBbox,
		homeFocusCenter: res.focusCenter,
		homeFocusContext: {
			geo_id: res.clickedGeoId,
			nombre: res.profile.territory.nombre,
			geo_level: res.profile.territory.geo_level,
			nombre_prov: res.profile.territory.nombre_prov,
			nombre_dpto: res.profile.territory.nombre_dpto
		},
		homeLabelPoints: res.labelPoints,
		homeTerritoryCounts: res.profile.official_counts,
		homeCameraOverride: null,
		activeQueryLabel: `${topicTitle} · ${res.profile.territory.nombre} (${formatGeoLevelLabel(res.nextLevel)})`,
		selectedGeoIds: [res.clickedGeoId],
		openHeroGeoId: res.reachedDistritoLeaf ? res.clickedGeoId : null
	};
}
