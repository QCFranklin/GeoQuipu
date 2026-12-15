import { describe, expect, it } from 'vitest';
import {
	buildExplorerProvenance,
	buildExplorerRows,
	FALLBACK_DATASETS
} from './explorer-helpers';

describe('explorer-helpers Census 2017 & 2025 support', () => {
	it('includes censo_2017 and censo_2025 without ENAHO in fallback datasets and maps indicator rows', () => {
		expect(FALLBACK_DATASETS.some((d) => d.dataset_id === 'censo_2017')).toBe(true);
		expect(FALLBACK_DATASETS.some((d) => d.dataset_id === 'censo_2025')).toBe(true);
		expect(FALLBACK_DATASETS.some((d) => d.dataset_id === 'enaho_2024')).toBe(false);

		const rows = buildExplorerRows({
			metricId: 'viv_agua_red_publica',
			activeUnit: 'percent',
			classicRows: null,
			indicatorRows: [
				{
					geo_id: 'dpto:08',
					codigo: '08',
					nombre: 'Cusco',
					display_value: 79.4,
					ci_low: 79.2,
					ci_high: 79.6,
					den: 380000,
					suppressed: false,
					quality_flags: []
				},
				{
					geo_id: 'dpto:21',
					codigo: '21',
					nombre: 'Puno',
					display_value: 63.1,
					ci_low: 62.9,
					ci_high: 63.3,
					den: 410000,
					suppressed: false,
					quality_flags: ['small_n']
				}
			],
			mosaicFiltered: [],
			mosaicAll: []
		});

		expect(rows).toHaveLength(2);
		expect(rows[0].value).toBe(79.4);
		expect(rows[1].ci_low).toBe(62.9);

		const prov = buildExplorerProvenance({
			metricId: 'viv_agua_red_publica',
			datasetId: 'censo_2025',
			mapGeoLevel: 'departamento',
			scopeGeoId: null,
			classicProvenance: null,
			indicatorProvenance: {
				release_id: 'dr-dev-r0',
				catalog_version: '2026.12.0',
				dataset_id: 'censo_2025',
				metric_id: 'viv_agua_red_publica',
				metric_version: 1,
				geo_level: 'departamento',
				territory_scope: 'pais:PER',
				source_table: 'metric_agregados',
				n_units: 26,
				n_units_suppressed: 0,
				n_observations_valid: 8200000,
				n_excluded_or_missing: 0,
				statistical_methods: ['wilson_ci'],
				warnings: [],
				citation: 'INEI Censos Nacionales 2025',
				execution_ms: 3
			},
			mosaicCount: 0
		});
		expect(prov?.dataset_id).toBe('censo_2025');
		expect(prov?.source_table).toBe('metric_agregados');
	});
});
