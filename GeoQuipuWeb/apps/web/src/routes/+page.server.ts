import { getSsgCatalog, getSsgTerritoriesSnapshot } from '$lib/server/ssg-data';

export const prerender = true;

export function load() {
	const catalog = getSsgCatalog();
	const territories = getSsgTerritoriesSnapshot();

	const dpto2025 = (territories.by_dataset.censo_2025 ?? []).filter(
		(item) => item.geo_level === 'departamento'
	);
	const dpto2017 = (territories.by_dataset.censo_2017 ?? []).filter(
		(item) => item.geo_level === 'departamento'
	);
	const featuredTerritories = [...(dpto2025.length > 0 ? dpto2025 : dpto2017)]
		.sort((a, b) => (b.pob_censada ?? 0) - (a.pob_censada ?? 0))
		.slice(0, 8);

	return {
		releaseId: catalog.release_id,
		datasets: catalog.datasets,
		metricCount: catalog.metrics.length,
		metrics: catalog.metrics,
		featuredMetrics: catalog.metrics.slice(0, 6),
		totalsByDataset: territories.totals_by_dataset,
		dptoRowsByDataset: {
			censo_2025: dpto2025,
			censo_2017: dpto2017
		},
		featuredTerritories
	};
}
