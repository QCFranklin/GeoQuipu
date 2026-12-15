import type { GeoQuipuApiClient } from '$lib/api';
import type { GeoLevel, TerritoryEntry, TerritoryProfile } from '$lib/api/types';

export type DoubleClickActionMode = 'drill' | 'modal';

export interface HierarchyLevelSpec {
	id: GeoLevel;
	label: string;
	shortLabel: string;
	subdistrital: boolean;
}

export const TERRITORY_HIERARCHY: ReadonlyArray<HierarchyLevelSpec> = [
	{ id: 'pais', label: 'País', shortLabel: 'País', subdistrital: false },
	{ id: 'departamento', label: 'Departamento / Región', shortLabel: 'Dpto / Región', subdistrital: false },
	{ id: 'provincia', label: 'Provincia', shortLabel: 'Provincia', subdistrital: false },
	{ id: 'distrito', label: 'Distrito', shortLabel: 'Distrito', subdistrital: false },
	{ id: 'centro_poblado', label: 'Barrios / Urbanizaciones', shortLabel: 'Barrios / Urb.', subdistrital: true },
	{ id: 'manzana', label: 'Manzanas', shortLabel: 'Manzanas', subdistrital: true }
] as const;

export function isSubdistritalLevel(level: string | null | undefined): boolean {
	return level === 'centro_poblado' || level === 'zona' || level === 'manzana';
}

export function normalizeHierarchyLevel(level: string | null | undefined): GeoLevel {
	if (level === 'pais') return 'pais';
	if (level === 'departamento') return 'departamento';
	if (level === 'provincia') return 'provincia';
	if (level === 'distrito') return 'distrito';
	if (level === 'centro_poblado' || level === 'zona') return 'centro_poblado';
	if (level === 'manzana') return 'manzana';
	return 'departamento';
}

export function levelFromGeoId(geoId: string | null | undefined): GeoLevel {
	if (!geoId || geoId === 'pais:PER') return 'pais';
	if (geoId.startsWith('dpto:')) return 'departamento';
	if (geoId.startsWith('prov:')) return 'provincia';
	if (geoId.startsWith('dist:')) return 'distrito';
	if (geoId.startsWith('harm:')) {
		const code = geoId.split(':').at(-1) ?? '';
		if (code.length === 2) return 'departamento';
		if (code.length === 4) return 'provincia';
		return 'distrito';
	}
	return 'distrito';
}

export function nextDrillLevelForGeo(geoId: string): GeoLevel {
	const lvl = levelFromGeoId(geoId);
	if (lvl === 'pais') return 'departamento';
	if (lvl === 'departamento') return 'provincia';
	if (lvl === 'provincia') return 'distrito';
	if (lvl === 'distrito') return 'centro_poblado';
	return 'manzana';
}

export function resolveLevelTransition(
	targetLevel: GeoLevel,
	currentScopeGeoId: string | null
): { level: GeoLevel; geo: string | null } {
	if (targetLevel === 'pais') {
		return { level: 'pais', geo: null };
	}
	if (!currentScopeGeoId || currentScopeGeoId === 'pais:PER') {
		return { level: targetLevel, geo: null };
	}
	const scopeLvl = levelFromGeoId(currentScopeGeoId);
	const [, scopeCode = ''] = currentScopeGeoId.split(':');
	if (targetLevel === 'departamento') {
		if (scopeLvl === 'departamento') {
			return { level: 'departamento', geo: currentScopeGeoId };
		}
		return { level: 'departamento', geo: null };
	}
	if (targetLevel === 'provincia') {
		if (scopeLvl === 'distrito' && scopeCode.length >= 2) {
			return { level: 'provincia', geo: `dpto:${scopeCode.slice(0, 2)}` };
		}
		if (scopeLvl === 'provincia' && scopeCode.length >= 2) {
			return { level: 'provincia', geo: `dpto:${scopeCode.slice(0, 2)}` };
		}
		return { level: 'provincia', geo: currentScopeGeoId };
	}
	if (targetLevel === 'distrito') {
		if (scopeLvl === 'distrito' && scopeCode.length >= 4) {
			return { level: 'distrito', geo: `prov:${scopeCode.slice(0, 4)}` };
		}
		return { level: 'distrito', geo: currentScopeGeoId };
	}
	return { level: targetLevel, geo: currentScopeGeoId };
}

export function buildRouteDrillPatch(
	clickedGeoId: string,
	canonicalFn: (gid: string) => string = (gid) => gid
): { action: 'drill' | 'modal'; geo: string; level?: GeoLevel } {
	const gid = canonicalFn(clickedGeoId);
	const lvl = levelFromGeoId(gid);
	if (lvl === 'departamento') return { action: 'drill', geo: gid, level: 'provincia' };
	if (lvl === 'provincia') return { action: 'drill', geo: gid, level: 'distrito' };
	return { action: 'modal', geo: gid };
}

export interface HierarchyDrillResult {
	profile: TerritoryProfile;
	clickedGeoId: string;
	clickedLevel: GeoLevel;
	nextLevel: GeoLevel;
	nextParentGeoId: string | null;
	isolatedGeoId: string | null;
	filterPrefix: string | null;
	focusBbox: readonly [number, number, number, number] | null;
	focusCenter: readonly [number, number] | null;
	labelPoints: Record<string, readonly [number, number]>;
	reachedDistritoLeaf: boolean;
}

export function extractEntryBbox(
	territory: TerritoryEntry | Record<string, unknown> | null | undefined
): readonly [number, number, number, number] | null {
	const raw = (territory as Record<string, unknown> | undefined)?.bbox;
	if (!Array.isArray(raw) || raw.length !== 4) return null;
	const nums = raw.map(Number);
	return nums.some((n) => !Number.isFinite(n)) ? null : [nums[0], nums[1], nums[2], nums[3]];
}

export function buildFilterPrefixForScope(parentGeoId: string | null, childLevel: GeoLevel): string | null {
	if (!parentGeoId || parentGeoId === 'pais:PER') return null;
	const [, code = ''] = parentGeoId.split(':');
	if (!code) return null;
	if (childLevel === 'provincia' && parentGeoId.startsWith('dpto:')) return `prov:${code}`;
	if (childLevel === 'distrito' && (parentGeoId.startsWith('dpto:') || parentGeoId.startsWith('prov:'))) {
		return `dist:${code}`;
	}
	return null;
}

export async function resolveDoubleClickDrill(params: {
	api: GeoQuipuApiClient;
	clickedGeoId: string;
	datasetId: string;
	targetSubLevel?: GeoLevel;
}): Promise<HierarchyDrillResult> {
	const { api, clickedGeoId, datasetId, targetSubLevel } = params;
	const prof = await api.getTerritoryProfile(clickedGeoId, datasetId);
	const t = prof.territory;
	const resolvedGeoId = t.geo_id;
	const clickedLevel = normalizeHierarchyLevel(t.geo_level);
	const focusBbox = extractEntryBbox(t);
	const focusCenter: readonly [number, number] | null =
		t.lon != null && t.lat != null ? [t.lon, t.lat] : null;

	const labelPoints: Record<string, readonly [number, number]> = {};
	if (t.lon != null && t.lat != null) {
		labelPoints[resolvedGeoId] = [t.lon, t.lat];
	}
	for (const child of prof.children_sample) {
		if (child.lon != null && child.lat != null) {
			labelPoints[child.geo_id] = [child.lon, child.lat];
		}
	}

	if (clickedLevel === 'departamento' || clickedLevel === 'provincia') {
		const nextLevel: GeoLevel =
			targetSubLevel && !isSubdistritalLevel(targetSubLevel)
				? targetSubLevel
				: clickedLevel === 'departamento'
					? 'provincia'
					: 'distrito';
		return {
			profile: prof,
			clickedGeoId: resolvedGeoId,
			clickedLevel,
			nextLevel,
			nextParentGeoId: resolvedGeoId,
			isolatedGeoId: null,
			filterPrefix: buildFilterPrefixForScope(resolvedGeoId, nextLevel),
			focusBbox,
			focusCenter,
			labelPoints,
			reachedDistritoLeaf: false
		};
	}

	return {
		profile: prof,
		clickedGeoId: resolvedGeoId,
		clickedLevel,
		nextLevel: targetSubLevel ?? 'distrito',
		nextParentGeoId: t.parent_geo_id ?? null,
		isolatedGeoId: resolvedGeoId,
		filterPrefix: null,
		focusBbox,
		focusCenter,
		labelPoints,
		reachedDistritoLeaf: true
	};
}
