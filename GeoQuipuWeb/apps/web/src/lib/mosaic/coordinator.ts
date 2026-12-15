import * as duckdb from '@duckdb/duckdb-wasm';
import duckdbEhWorker from '@duckdb/duckdb-wasm/dist/duckdb-browser-eh.worker.js?url';
import duckdbMvpWorker from '@duckdb/duckdb-wasm/dist/duckdb-browser-mvp.worker.js?url';
import duckdbEhWasm from '@duckdb/duckdb-wasm/dist/duckdb-eh.wasm?url';
import duckdbMvpWasm from '@duckdb/duckdb-wasm/dist/duckdb-mvp.wasm?url';
import { Coordinator, wasmConnector } from '@uwdata/mosaic-core';
import type { GeoLevel } from '$lib/api/types';

export interface AggregateParquetRow {
	dataset_id: string;
	geo_id: string;
	parent_geo_id: string | null;
	geo_level: string;
	codigo: string;
	nombre: string;
	viviendas_empadronadas: number | null;
	hogares: number | null;
	pob_censada: number | null;
	source_mode: string;
}

export interface MosaicHistogramBin {
	binIndex: number;
	minVal: number;
	maxVal: number;
	count: number;
}

interface MosaicRuntime {
	db: duckdb.AsyncDuckDB;
	coordinator: Coordinator;
	registeredTables: Set<string>;
}

let runtimePromise: Promise<MosaicRuntime> | null = null;

async function initMosaicRuntime(): Promise<MosaicRuntime> {
	const bundles: duckdb.DuckDBBundles = {
		mvp: { mainModule: duckdbMvpWasm, mainWorker: duckdbMvpWorker },
		eh: { mainModule: duckdbEhWasm, mainWorker: duckdbEhWorker }
	};
	const bundle = await duckdb.selectBundle(bundles);
	const workerUrl = bundle.mainWorker ?? duckdbMvpWorker;
	const worker = new Worker(workerUrl, { type: 'classic' });
	const logger = new duckdb.VoidLogger();
	const db = new duckdb.AsyncDuckDB(logger, worker);
	await db.instantiate(bundle.mainModule, bundle.pthreadWorker);

	const connector = wasmConnector({
		duckdb: db as unknown as NonNullable<Parameters<typeof wasmConnector>[0]>['duckdb']
	});
	const coordinator = new Coordinator(connector);
	return { db, coordinator, registeredTables: new Set() };
}

export async function getMosaicRuntime(): Promise<MosaicRuntime> {
	if (!runtimePromise) {
		runtimePromise = initMosaicRuntime().catch((err) => {
			runtimePromise = null;
			throw err;
		});
	}
	return runtimePromise;
}

function sanitizeTableName(name: string): string {
	return name.replace(/[^a-zA-Z0-9_]/g, '_');
}

/**
 * Descarga el artefacto ligero Parquet oficial (`/api/v1/assets/web/{dataset}_agregados_{level}.parquet`)
 * y lo registra en DuckDB-Wasm + Mosaic Coordinator sin depender de CDN externo.
 */
export async function loadAggregateParquetViaMosaic(
	datasetId: string,
	geoLevel: GeoLevel
): Promise<{ tableName: string; rows: AggregateParquetRow[]; engine: 'duckdb-wasm' }> {
	const safeLevel = ['pais', 'departamento', 'provincia', 'distrito'].includes(geoLevel)
		? geoLevel
		: 'departamento';
	const filename = `${datasetId}_agregados_${safeLevel}.parquet`;
	const tableName = sanitizeTableName(`agg_${datasetId}_${safeLevel}`);
	const runtime = await getMosaicRuntime();

	if (!runtime.registeredTables.has(tableName)) {
		const resp = await fetch(`/api/v1/assets/web/${encodeURIComponent(filename)}`);
		if (!resp.ok) {
			throw new Error(`No se pudo cargar ${filename} (${resp.status}).`);
		}
		const bytes = new Uint8Array(await resp.arrayBuffer());
		await runtime.db.registerFileBuffer(filename, bytes);
		const conn = await runtime.db.connect();
		try {
			await conn.query(
				`CREATE OR REPLACE TABLE ${tableName} AS SELECT * FROM read_parquet('${filename}')`
			);
		} finally {
			await conn.close();
		}
		runtime.registeredTables.add(tableName);
	}

	const conn = await runtime.db.connect();
	try {
		const result = await conn.query(
			`SELECT CAST(dataset_id AS VARCHAR) AS dataset_id,
				CAST(geo_id AS VARCHAR) AS geo_id,
				CAST(parent_geo_id AS VARCHAR) AS parent_geo_id,
				CAST(geo_level AS VARCHAR) AS geo_level,
				CAST(codigo AS VARCHAR) AS codigo,
				CAST(nombre AS VARCHAR) AS nombre,
				CAST(viviendas_empadronadas AS DOUBLE) AS viviendas_empadronadas,
				CAST(hogares AS DOUBLE) AS hogares,
				CAST(pob_censada AS DOUBLE) AS pob_censada,
				CAST(source_mode AS VARCHAR) AS source_mode
			 FROM ${tableName}
			 ORDER BY codigo ASC`
		);

		const rows: AggregateParquetRow[] = [];
		const arr = result.toArray();
		for (const item of arr) {
			const rec = item.toJSON() as Record<string, unknown>;
			rows.push({
				dataset_id: String(rec.dataset_id ?? datasetId),
				geo_id: String(rec.geo_id ?? ''),
				parent_geo_id: rec.parent_geo_id ? String(rec.parent_geo_id) : null,
				geo_level: String(rec.geo_level ?? safeLevel),
				codigo: String(rec.codigo ?? ''),
				nombre: String(rec.nombre ?? ''),
				viviendas_empadronadas:
					typeof rec.viviendas_empadronadas === 'number' ? rec.viviendas_empadronadas : null,
				hogares: typeof rec.hogares === 'number' ? rec.hogares : null,
				pob_censada: typeof rec.pob_censada === 'number' ? rec.pob_censada : null,
				source_mode: String(rec.source_mode ?? 'oficial')
			});
		}
		return { tableName, rows, engine: 'duckdb-wasm' };
	} finally {
		await conn.close();
	}
}

export async function queryMosaicSummaryViaSql(
	tableName: string,
	column: 'pob_censada' | 'hogares' | 'viviendas_empadronadas'
): Promise<{ count: number; total: number; avg: number; maxVal: number } | null> {
	try {
		const runtime = await getMosaicRuntime();
		if (!runtime.registeredTables.has(tableName)) return null;
		const res = await runtime.coordinator.query(
			`SELECT COUNT(*) AS n, SUM(${column}) AS total, AVG(${column}) AS prom, MAX(${column}) AS mx FROM ${tableName}`
		);
		const first = (res as { toArray?: () => Array<Record<string, unknown>> })?.toArray?.()?.[0];
		if (!first) return null;
		return {
			count: Number(first.n ?? 0),
			total: Number(first.total ?? 0),
			avg: Number(first.prom ?? 0),
			maxVal: Number(first.mx ?? 0)
		};
	} catch {
		return null;
	}
}
