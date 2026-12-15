import { tableFromIPC, type Vector } from 'apache-arrow';
import type { AnalysisProvenance } from '$lib/api/types';

export interface ArrowEnvelope {
	provenance?: AnalysisProvenance | null;
	summary?: Record<string, unknown> | null;
	[key: string]: unknown;
}

export interface DecodedArrowTable<TRow = Record<string, unknown>> {
	rows: TRow[];
	rowCount: number;
	schemaFields: string[];
	envelope: ArrowEnvelope;
	provenance: AnalysisProvenance | null;
	summary: Record<string, unknown> | null;
}

const TEXT_CODE_COLUMNS = new Set([
	'geo_id',
	'parent_geo_id',
	'codigo',
	'ubigeo',
	'cod_dpto',
	'cod_prov',
	'harmonized_geo_id',
	'source_geo_id',
	'target_geo_id'
]);

/**
 * Convierte cualquier valor escalar o vector Arrow a primitivo seguro JS.
 * Preserva códigos territoriales (`geo_id`, `ubigeo`) estrictamente como texto.
 */
function toJsValue(value: unknown, fieldName: string): unknown {
	if (value === null || value === undefined) {
		return null;
	}
	if (TEXT_CODE_COLUMNS.has(fieldName)) {
		return String(value);
	}
	if (typeof value === 'bigint') {
		return Number(value);
	}
	if (typeof value === 'number') {
		return Number.isNaN(value) ? null : value;
	}
	if (value instanceof Uint8Array) {
		return Array.from(value);
	}
	if (ArrayBuffer.isView(value)) {
		if ('length' in value && typeof (value as { length: unknown }).length === 'number') {
			return Array.from(value as unknown as ArrayLike<number>);
		}
		return Array.from(new Uint8Array(value.buffer, value.byteOffset, value.byteLength));
	}
	if (
		typeof value === 'object' &&
		value !== null &&
		'toArray' in value &&
		typeof (value as { toArray: unknown }).toArray === 'function'
	) {
		const raw = (value as { toArray: () => ArrayLike<unknown> }).toArray();
		return Array.from(raw, (item) => toJsValue(item, fieldName));
	}
	return value;
}

/**
 * Decodifica un stream binario Apache Arrow IPC (`application/vnd.apache.arrow.stream`)
 * en filas tipadas junto con el sobre `geoquipu:envelope` (metadatos y `AnalysisProvenance`).
 */
export function decodeArrowIpc<TRow extends Record<string, unknown> = Record<string, unknown>>(
	buffer: ArrayBuffer | Uint8Array
): DecodedArrowTable<TRow> {
	const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
	const table = tableFromIPC(bytes);

	let envelope: ArrowEnvelope = {};
	const rawMeta = table.schema.metadata.get('geoquipu:envelope');
	if (rawMeta) {
		try {
			envelope = JSON.parse(rawMeta) as ArrowEnvelope;
		} catch {
			envelope = {};
		}
	}

	const fields = table.schema.fields.map((field) => field.name);
	const columnVectors: Array<{ name: string; vec: Vector | null }> = fields.map((name) => ({
		name,
		vec: table.getChild(name)
	}));

	const rowCount = table.numRows;
	const rows: TRow[] = new Array<TRow>(rowCount);

	for (let r = 0; r < rowCount; r += 1) {
		const record: Record<string, unknown> = {};
		for (let c = 0; c < columnVectors.length; c += 1) {
			const { name, vec } = columnVectors[c];
			record[name] = vec ? toJsValue(vec.get(r), name) : null;
		}
		rows[r] = record as TRow;
	}

	return {
		rows,
		rowCount,
		schemaFields: fields,
		envelope,
		provenance: (envelope.provenance as AnalysisProvenance | null) ?? null,
		summary: (envelope.summary as Record<string, unknown> | null) ?? null
	};
}

function escapeCsvCell(value: unknown): string {
	if (value === null || value === undefined) {
		return '';
	}
	const text = typeof value === 'object' ? JSON.stringify(value) : String(value);
	if (text.includes(',') || text.includes('"') || text.includes('\n') || text.includes('\r')) {
		return `"${text.replace(/"/g, '""')}"`;
	}
	return text;
}

export interface CsvColumnDef {
	key: string;
	label: string;
}

/**
 * Serializa filas a CSV RFC-4180 anteponiendo la ficha de procedencia oficial `AnalysisProvenance`.
 */
export function buildCsvWithProvenance(
	rows: ReadonlyArray<Record<string, unknown>>,
	columns: ReadonlyArray<CsvColumnDef>,
	provenance: AnalysisProvenance | null
): string {
	const lines: string[] = ['\uFEFF# GeoQuipu - Exportación con Procedencia Oficial INEI'];
	if (provenance) {
		const datasets = provenance.comparison_dataset_id
			? `${provenance.dataset_id} ↔ ${provenance.comparison_dataset_id}`
			: provenance.dataset_id;
		const methods = provenance.statistical_methods?.join(', ') || 'conteo/consulta';
		lines.push(
			`# Tabla: ${provenance.source_table} | Release: ${provenance.release_id} | Ámbito: ${provenance.territory_scope}`
		);
		lines.push(
			`# Dataset: ${datasets} | Nivel: ${provenance.geo_level} | Válidas: ${provenance.n_observations_valid}/${provenance.n_units}`
		);
		lines.push(`# Métodos: ${methods} | Citación: ${provenance.citation}`);
		if (provenance.warnings && provenance.warnings.length > 0) {
			lines.push(`# Advertencias: ${provenance.warnings.join(' ; ')}`);
		}
	}
	lines.push(columns.map((col) => escapeCsvCell(col.label)).join(','));
	for (const row of rows) {
		lines.push(columns.map((col) => escapeCsvCell(row[col.key])).join(','));
	}
	return lines.join('\r\n') + '\r\n';
}

export function triggerBrowserDownload(
	content: BlobPart,
	filename: string,
	mimeType: string
): void {
	const blob = new Blob([content], { type: mimeType });
	const url = URL.createObjectURL(blob);
	const link = document.createElement('a');
	link.href = url;
	link.download = filename;
	link.style.display = 'none';
	document.body.appendChild(link);
	link.click();
	link.remove();
	setTimeout(() => URL.revokeObjectURL(url), 1000);
}
