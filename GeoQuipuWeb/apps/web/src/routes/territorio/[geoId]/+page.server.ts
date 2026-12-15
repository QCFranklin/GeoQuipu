import { error } from '@sveltejs/kit';
import { fromTerritorySlug, toTerritorySlug } from '$lib/state/url-params';
import {
	getSsgCatalog,
	getSsgKeyPrerenderGeoIds,
	getSsgTerritoryProfile
} from '$lib/server/ssg-data';
import type { EntryGenerator, PageServerLoad } from './$types';

export const prerender = 'auto';

export const entries: EntryGenerator = () => {
	return getSsgKeyPrerenderGeoIds().map((geoId) => ({ geoId: toTerritorySlug(geoId) }));
};

export const load: PageServerLoad = ({ params }) => {
	const geoId = fromTerritorySlug(params.geoId);
	const profile = getSsgTerritoryProfile(geoId, 'censo_2025');
	if (!profile) {
		error(404, {
			message: `Territorio oficial INEI no encontrado: ${geoId}`
		});
	}

	const catalog = getSsgCatalog();
	return {
		profile,
		releaseId: catalog.release_id,
		datasets: catalog.datasets
	};
};
