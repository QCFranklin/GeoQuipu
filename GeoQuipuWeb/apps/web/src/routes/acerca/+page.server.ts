import { getSsgCatalog } from '$lib/server/ssg-data';
import type { PageServerLoad } from './$types';

export const prerender = true;

export const load: PageServerLoad = () => {
	const catalog = getSsgCatalog();
	return {
		releaseId: catalog.release_id,
		datasets: catalog.datasets,
		metricCount: catalog.metrics.length
	};
};
