import { getSsgCatalog, getSsgMethodologySummary } from '$lib/server/ssg-data';
import type { PageServerLoad } from './$types';

export const prerender = true;

export const load: PageServerLoad = () => {
	const catalog = getSsgCatalog();
	return {
		releaseId: catalog.release_id,
		generatedAt: catalog.generated_at,
		datasets: catalog.datasets,
		metrics: catalog.metrics,
		notes: catalog.notes,
		summary: getSsgMethodologySummary()
	};
};
