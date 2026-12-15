import { error } from '@sveltejs/kit';
import { getSsgCatalog, getSsgMetricDetail } from '$lib/server/ssg-data';
import type { EntryGenerator, PageServerLoad } from './$types';

export const prerender = true;

export const entries: EntryGenerator = () => {
	return getSsgCatalog().metrics.map((m) => ({ metricId: m.metric_id }));
};

export const load: PageServerLoad = ({ params }) => {
	const detail = getSsgMetricDetail(params.metricId);
	if (!detail) {
		error(404, {
			message: `Métrica no registrada en el catálogo semántico: ${params.metricId}`
		});
	}
	return {
		detail,
		releaseId: getSsgCatalog().release_id
	};
};
