import { tableFromArrays, tableToIPC } from 'apache-arrow';
import { describe, expect, it } from 'vitest';
import type { AnalysisProvenance } from '$lib/api/types';
import { buildCsvWithProvenance, decodeArrowIpc } from './decoder';

const SAMPLE_PROVENANCE: AnalysisProvenance = {
	release_id: 'dr-dev-r0',
	catalog_version: '2026.01',
	dataset_id: 'censo_2017',
	metric_id: 'agg_pob_censada',
	metric_version: 1,
	geo_level: 'distrito',
	territory_scope: 'departamento:08',
	source_table: 'agregados_inei',
	n_units: 2,
	n_units_suppressed: 0,
	n_observations_valid: 2,
	n_excluded_or_missing: 0,
	statistical_methods: ['conteo_oficial'],
	citation: 'INEI (2018). Censos Nacionales 2017.',
	execution_ms: 14.2
};

describe('Arrow IPC decoder and CSV provenance export', () => {
	it('decodes Arrow IPC stream preserving UBIGEO leading zeros and envelope metadata', () => {
		const table = tableFromArrays({
			geo_id: ['distrito:080101', 'distrito:010203'],
			codigo: ['080101', '010203'],
			value: new Float64Array([114630, 8450]),
			suppressed: [false, false]
		});
		table.schema.metadata.set(
			'geoquipu:envelope',
			JSON.stringify({
				provenance: SAMPLE_PROVENANCE,
				summary: { n_units: 2, n_valid: 2 }
			})
		);

		const ipcBytes = tableToIPC(table, 'stream');
		const decoded = decodeArrowIpc(ipcBytes);

		expect(decoded.rowCount).toBe(2);
		expect(decoded.rows[0].geo_id).toBe('distrito:080101');
		expect(decoded.rows[0].codigo).toBe('080101');
		expect(decoded.rows[1].codigo).toBe('010203');
		expect(typeof decoded.rows[1].codigo).toBe('string');
		expect(decoded.rows[0].value).toBe(114630);
		expect(decoded.provenance?.release_id).toBe('dr-dev-r0');
		expect(decoded.provenance?.citation).toContain('INEI (2018)');
		expect(decoded.summary?.n_units).toBe(2);
	});

	it('serializes CSV with UTF-8 BOM, AnalysisProvenance comments, and RFC-4180 escaping', () => {
		const csv = buildCsvWithProvenance(
			[
				{ codigo: '080101', nombre: 'Cusco, Centro', value: 114630 },
				{ codigo: '010203', nombre: 'Distrito "A"', value: 8450 }
			],
			[
				{ key: 'codigo', label: 'UBIGEO' },
				{ key: 'nombre', label: 'Nombre' },
				{ key: 'value', label: 'Población' }
			],
			SAMPLE_PROVENANCE
		);

		expect(csv.startsWith('\uFEFF# GeoQuipu')).toBe(true);
		expect(csv).toContain('# Tabla: agregados_inei | Release: dr-dev-r0');
		expect(csv).toContain('# Métodos: conteo_oficial | Citación: INEI (2018). Censos Nacionales 2017.');
		expect(csv).toContain('080101,"Cusco, Centro",114630');
		expect(csv).toContain('010203,"Distrito ""A""",8450');
	});
});
