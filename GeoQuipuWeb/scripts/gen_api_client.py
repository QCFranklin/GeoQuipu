"""Genera `openapi.json` y el cliente TypeScript estricto en `apps/web/src/lib/api/`."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR / "apps" / "api" / "src") not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / "apps" / "api" / "src"))

from geoquipu_api.deps import create_app_container  # noqa: E402
from geoquipu_api.main import create_app  # noqa: E402
from geoquipu_api.services.catalog_service import (  # noqa: E402
    get_metric_detail,
    list_datasets,
    list_metrics,
)
from geoquipu_api.settings import ApiSettings  # noqa: E402


def _sanitize_ts_ident(name: str) -> str:
    cleaned = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in name)
    if not cleaned or cleaned[0].isdigit():
        return f"Schema_{cleaned}"
    return cleaned


def _prop_name_ts(name: str) -> str:
    if name.isidentifier() and not name.startswith("_"):
        return name
    return json.dumps(name)


def _schema_to_ts(node: dict[str, Any], indent: int = 0) -> str:
    if "$ref" in node:
        ref = str(node["$ref"]).rsplit("/", 1)[-1]
        return _sanitize_ts_ident(ref)

    if "const" in node:
        return json.dumps(node["const"])

    if "enum" in node:
        return " | ".join(json.dumps(v) for v in node["enum"])

    for composite_key, joiner in (("anyOf", " | "), ("oneOf", " | "), ("allOf", " & ")):
        if composite_key in node:
            parts = [_schema_to_ts(sub, indent) for sub in node[composite_key]]
            deduped = list(dict.fromkeys(parts))
            return joiner.join(deduped) if deduped else "unknown"

    schema_type = node.get("type")
    if schema_type == "string":
        return "string"
    if schema_type in {"integer", "number"}:
        return "number"
    if schema_type == "boolean":
        return "boolean"
    if schema_type == "null":
        return "null"
    if schema_type == "array":
        items = node.get("items")
        elem = _schema_to_ts(items, indent) if isinstance(items, dict) else "unknown"
        if " | " in elem or " & " in elem:
            return f"Array<({elem})>"
        return f"{elem}[]"
    if schema_type == "object" or "properties" in node:
        props = node.get("properties")
        if isinstance(props, dict) and props:
            required = set(node.get("required", []))
            pad = "\t" * (indent + 1)
            end_pad = "\t" * indent
            lines: list[str] = ["{"]
            for prop_key, prop_schema in props.items():
                opt = "" if prop_key in required else "?"
                prop_ts = (
                    _schema_to_ts(prop_schema, indent + 1)
                    if isinstance(prop_schema, dict)
                    else "unknown"
                )
                lines.append(f"{pad}{_prop_name_ts(prop_key)}{opt}: {prop_ts};")
            lines.append(f"{end_pad}}}")
            return "\n".join(lines)

        addl = node.get("additionalProperties")
        if isinstance(addl, dict):
            val_ts = _schema_to_ts(addl, indent)
            return f"Record<string, {val_ts}>"
        return "Record<string, unknown>"

    return "unknown"


def _render_types_ts(openapi: dict[str, Any]) -> str:
    schemas = openapi.get("components", {}).get("schemas", {})
    lines = [
        "// Archivo autogenerado por `just gen-client` desde `/api/v1/openapi.json`.",
        "",
    ]
    for raw_name in sorted(schemas):
        ident = _sanitize_ts_ident(raw_name)
        node = schemas[raw_name]
        if (
            isinstance(node, dict)
            and (node.get("type") == "object" or "properties" in node)
            and "anyOf" not in node
            and "oneOf" not in node
            and "allOf" not in node
        ):
            body = _schema_to_ts(node, indent=0)
            if body.startswith("{"):
                lines.append(f"export interface {ident} {body}")
            else:
                lines.append(f"export type {ident} = {body};")
        else:
            ts_expr = _schema_to_ts(node if isinstance(node, dict) else {}, indent=0)
            lines.append(f"export type {ident} = {ts_expr};")
        lines.append("")
    return "\n".join(lines)


def _render_client_ts() -> str:
    return """// Cliente HTTP tipado autogenerado para GeoQuipu API (`/api/v1`).

import type {
\tClassicStatsRequest,
\tDatasetInfo,
\tDecisionBriefRequest,
\tDecisionBriefResponse,
\tHealthResponse,
\tIndicatorQueryRequest,
\tIndicatorQueryResponse,
\tIntercensalQueryRequest,
\tIntercensalQueryResponse,
\tJobQueuedResponse,
\tJobStatusResponse,
\tMethodologyNoteResponse,
\tMetricDetail,
\tMetricSummaryItem,
\tProblemDetail,
\tSpatialStatsRequest,
\tTerritoryBenchmarkRequest,
\tTerritoryBenchmarkResponse,
\tTerritoryProfile,
\tTerritoryRankRequest,
\tTerritoryRankResponse,
\tTerritoryResolveResponse,
} from './types';

export class GeoQuipuHttpError extends Error {
\treadonly status: number;
\treadonly problem: ProblemDetail | null;

\tconstructor(status: number, message: string, problem: ProblemDetail | null = null) {
\t\tsuper(message);
\t\tthis.name = 'GeoQuipuHttpError';
\t\tthis.status = status;
\t\tthis.problem = problem;
\t}
}

export type ArrowStreamOrJobResult =
\t| { kind: 'arrow'; buffer: ArrayBuffer }
\t| { kind: 'job'; job: JobQueuedResponse };

export class GeoQuipuApiClient {
\tprivate readonly baseUrl: string;
\tprivate readonly fetchFn: typeof fetch;

\tconstructor(baseUrl = 'http://127.0.0.1:8000', fetchFn: typeof fetch = fetch) {
\t\tthis.baseUrl = baseUrl.replace(/\\/+$/, '');
\t\tthis.fetchFn = fetchFn;
\t}

\tprivate async buildHttpError(resp: Response, path: string): Promise<GeoQuipuHttpError> {
\t\tlet problem: ProblemDetail | null = null;
\t\ttry {
\t\t\tproblem = (await resp.json()) as ProblemDetail;
\t\t} catch {
\t\t\tproblem = null;
\t\t}
\t\treturn new GeoQuipuHttpError(
\t\t\tresp.status,
\t\t\tproblem?.detail ?? `Error HTTP ${resp.status} en ${path}`,
\t\t\tproblem,
\t\t);
\t}

\tprivate async requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
\t\tconst headers = new Headers(init.headers);
\t\theaders.set('Accept', 'application/json');
\t\tif (init.body && !headers.has('Content-Type')) {
\t\t\theaders.set('Content-Type', 'application/json');
\t\t}
\t\tconst resp = await this.fetchFn(`${this.baseUrl}${path}`, { ...init, headers });
\t\tif (!resp.ok) {
\t\t\tthrow await this.buildHttpError(resp, path);
\t\t}
\t\treturn (await resp.json()) as T;
\t}

\tasync requestArrowBuffer(path: string, body: unknown): Promise<ArrayBuffer> {
\t\tconst resp = await this.fetchFn(`${this.baseUrl}${path}`, {
\t\t\tmethod: 'POST',
\t\t\theaders: {
\t\t\t\tAccept: 'application/vnd.apache.arrow.stream',
\t\t\t\t'Content-Type': 'application/json',
\t\t\t},
\t\t\tbody: JSON.stringify(body),
\t\t});
\t\tif (!resp.ok) {
\t\t\tthrow await this.buildHttpError(resp, path);
\t\t}
\t\treturn await resp.arrayBuffer();
\t}

\tasync requestArrowOrJob(path: string, body: unknown): Promise<ArrowStreamOrJobResult> {
\t\tconst resp = await this.fetchFn(`${this.baseUrl}${path}`, {
\t\t\tmethod: 'POST',
\t\t\theaders: {
\t\t\t\tAccept: 'application/vnd.apache.arrow.stream',
\t\t\t\t'Content-Type': 'application/json',
\t\t\t},
\t\t\tbody: JSON.stringify(body),
\t\t});
\t\tif (!resp.ok) {
\t\t\tthrow await this.buildHttpError(resp, path);
\t\t}
\t\tif (resp.status === 202 || resp.headers.get('content-type')?.includes('application/json')) {
\t\t\treturn { kind: 'job', job: (await resp.json()) as JobQueuedResponse };
\t\t}
\t\treturn { kind: 'arrow', buffer: await resp.arrayBuffer() };
\t}

\tgetHealth(): Promise<HealthResponse> {
\t\treturn this.requestJson<HealthResponse>('/api/v1/health');
\t}

\tgetDatasets(): Promise<DatasetInfo[]> {
\t\treturn this.requestJson<DatasetInfo[]>('/api/v1/catalog/datasets');
\t}

\tgetMetrics(params?: {
\t\tdataset_id?: string;
\t\tdominio?: string;
\t\tcomparable_con?: string;
\t}): Promise<MetricSummaryItem[]> {
\t\tconst qs = new URLSearchParams();
\t\tif (params?.dataset_id) qs.set('dataset_id', params.dataset_id);
\t\tif (params?.dominio) qs.set('dominio', params.dominio);
\t\tif (params?.comparable_con) qs.set('comparable_con', params.comparable_con);
\t\tconst suffix = qs.toString() ? `?${qs.toString()}` : '';
\t\treturn this.requestJson<MetricSummaryItem[]>(`/api/v1/catalog/metrics${suffix}`);
\t}

\tgetMetricDetail(metricId: string): Promise<MetricDetail> {
\t\treturn this.requestJson<MetricDetail>(
\t\t\t`/api/v1/catalog/metrics/${encodeURIComponent(metricId)}`,
\t\t);
\t}

\tgetMethodology(params?: {
\t\tmetric_id?: string;
\t\tnota_id?: string;
\t}): Promise<MethodologyNoteResponse> {
\t\tconst qs = new URLSearchParams();
\t\tif (params?.metric_id) qs.set('metric_id', params.metric_id);
\t\tif (params?.nota_id) qs.set('nota_id', params.nota_id);
\t\tconst suffix = qs.toString() ? `?${qs.toString()}` : '';
\t\treturn this.requestJson<MethodologyNoteResponse>(`/api/v1/catalog/methodology${suffix}`);
\t}

\tresolveTerritory(params: {
\t\tq: string;
\t\tdataset_id?: string;
\t\tgeo_level?: string;
\t\tlimit?: number;
\t}): Promise<TerritoryResolveResponse> {
\t\tconst qs = new URLSearchParams({ q: params.q });
\t\tif (params.dataset_id) qs.set('dataset_id', params.dataset_id);
\t\tif (params.geo_level) qs.set('geo_level', params.geo_level);
\t\tif (params.limit !== undefined) qs.set('limit', String(params.limit));
\t\treturn this.requestJson<TerritoryResolveResponse>(`/api/v1/territory/resolve?${qs.toString()}`);
\t}

\tgetTerritoryProfile(geoId: string, datasetId = 'censo_2017'): Promise<TerritoryProfile> {
\t\tconst qs = new URLSearchParams({ dataset_id: datasetId });
\t\treturn this.requestJson<TerritoryProfile>(
\t\t\t`/api/v1/territory/${encodeURIComponent(geoId)}?${qs.toString()}`,
\t\t);
\t}

\tqueryIndicator(payload: IndicatorQueryRequest): Promise<IndicatorQueryResponse> {
\t\treturn this.requestJson<IndicatorQueryResponse>('/api/v1/query/indicator', {
\t\t\tmethod: 'POST',
\t\t\tbody: JSON.stringify(payload),
\t\t});
\t}

\tqueryIndicatorArrow(payload: IndicatorQueryRequest): Promise<ArrayBuffer> {
\t\treturn this.requestArrowBuffer('/api/v1/query/indicator', payload);
\t}

\tqueryIntercensal(payload: IntercensalQueryRequest): Promise<IntercensalQueryResponse> {
\t\treturn this.requestJson<IntercensalQueryResponse>('/api/v1/query/intercensal', {
\t\t\tmethod: 'POST',
\t\t\tbody: JSON.stringify(payload),
\t\t});
\t}

\tqueryIntercensalArrow(payload: IntercensalQueryRequest): Promise<ArrayBuffer> {
\t\treturn this.requestArrowBuffer('/api/v1/query/intercensal', payload);
\t}

\trankTerritories(payload: TerritoryRankRequest): Promise<TerritoryRankResponse> {
\t\treturn this.requestJson<TerritoryRankResponse>('/api/v1/decision/rank', {
\t\t\tmethod: 'POST',
\t\t\tbody: JSON.stringify(payload),
\t\t});
\t}

\tbenchmarkTerritory(payload: TerritoryBenchmarkRequest): Promise<TerritoryBenchmarkResponse> {
\t\treturn this.requestJson<TerritoryBenchmarkResponse>('/api/v1/decision/benchmark', {
\t\t\tmethod: 'POST',
\t\t\tbody: JSON.stringify(payload),
\t\t});
\t}

\tbuildDecisionBrief(payload: DecisionBriefRequest): Promise<DecisionBriefResponse> {
\t\treturn this.requestJson<DecisionBriefResponse>('/api/v1/decision/brief', {
\t\t\tmethod: 'POST',
\t\t\tbody: JSON.stringify(payload),
\t\t});
\t}

\trunClassicStats(
\t\tpayload: ClassicStatsRequest,
\t): Promise<Record<string, unknown> | JobQueuedResponse> {
\t\treturn this.requestJson<Record<string, unknown> | JobQueuedResponse>('/api/v1/stats/classic', {
\t\t\tmethod: 'POST',
\t\t\tbody: JSON.stringify(payload),
\t\t});
\t}

\trunClassicStatsArrow(payload: ClassicStatsRequest): Promise<ArrowStreamOrJobResult> {
\t\treturn this.requestArrowOrJob('/api/v1/stats/classic', payload);
\t}

\trunSpatialStats(
\t\tpayload: SpatialStatsRequest,
\t): Promise<Record<string, unknown> | JobQueuedResponse> {
\t\treturn this.requestJson<Record<string, unknown> | JobQueuedResponse>('/api/v1/stats/spatial', {
\t\t\tmethod: 'POST',
\t\t\tbody: JSON.stringify(payload),
\t\t});
\t}

\trunSpatialStatsArrow(payload: SpatialStatsRequest): Promise<ArrowStreamOrJobResult> {
\t\treturn this.requestArrowOrJob('/api/v1/stats/spatial', payload);
\t}

\tgetJobStatus(jobId: string): Promise<JobStatusResponse> {
\t\treturn this.requestJson<JobStatusResponse>(`/api/v1/jobs/${encodeURIComponent(jobId)}`);
\t}
}
"""


def _read_agg_counts(release_dir: Path, dataset_id: str) -> dict[str, dict[str, Any]]:
    """Lee conteos oficiales por `geo_id` desde Parquet `agg/` del release."""
    counts: dict[str, dict[str, Any]] = {}
    agg_dir = release_dir / dataset_id / "agg"
    if not agg_dir.is_dir():
        return counts
    for level in ("pais", "departamento", "provincia", "distrito"):
        path = agg_dir / f"agregados_{level}.parquet"
        if not path.is_file():
            continue
        df = pl.read_parquet(path)
        for row in df.iter_rows(named=True):
            gid = str(row["geo_id"])
            counts[gid] = {
                "pob_censada": (
                    int(row["pob_censada"]) if row.get("pob_censada") is not None else None
                ),
                "hogares": int(row["hogares"]) if row.get("hogares") is not None else None,
                "viviendas_empadronadas": (
                    int(row["viviendas_empadronadas"])
                    if row.get("viviendas_empadronadas") is not None
                    else None
                ),
                "source_mode": str(row.get("source_mode") or "oficial"),
            }
    return counts


def _export_ssg_snapshots(generated_dir: Path) -> None:
    """Exporta instantáneas estáticas del catálogo y territorios para SSG (`prerender = true`)."""
    generated_dir.mkdir(parents=True, exist_ok=True)
    container = create_app_container(
        api_settings=ApiSettings(api_enable_clickhouse=False, api_enable_valkey=False)
    )
    try:
        datasets = [d.model_dump(mode="json") for d in list_datasets(container)]
        metrics = [m.model_dump(mode="json") for m in list_metrics(container)]
        metric_details = {
            m["metric_id"]: get_metric_detail(container, m["metric_id"]).model_dump(mode="json")
            for m in metrics
        }
        catalog_payload = {
            "generated_at": datetime.now(UTC).isoformat(),
            "release_id": container.settings.geoquipu_data_release,
            "datasets": datasets,
            "metrics": metrics,
            "metric_details": metric_details,
            "notes": dict(sorted(container.catalog.notes.items())),
        }
        (generated_dir / "catalog.json").write_text(
            json.dumps(catalog_payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        by_dataset: dict[str, list[dict[str, Any]]] = {}
        totals_by_dataset: dict[str, dict[str, Any]] = {}
        all_geo_ids: set[str] = set()
        for ds_id in container.territory_index.datasets():
            counts = _read_agg_counts(container.release_dir, ds_id)
            entries: list[dict[str, Any]] = []
            dict_path = container.release_dir / ds_id / "dict" / "diccionario_geografico.parquet"
            if dict_path.is_file():
                for row in pl.read_parquet(dict_path).iter_rows(named=True):
                    gid = str(row["geo_id"])
                    all_geo_ids.add(gid)
                    agg = counts.get(gid, {})
                    item = {
                        "geo_id": gid,
                        "parent_geo_id": (
                            str(row["parent_geo_id"]) if row.get("parent_geo_id") else None
                        ),
                        "geo_level": str(row["geo_level"]),
                        "codigo": str(row["codigo"]),
                        "ubigeo": str(row["ubigeo"]) if row.get("ubigeo") else None,
                        "nombre": str(row["nombre"]),
                        "nombre_dpto": str(row["nombre_dpto"]) if row.get("nombre_dpto") else None,
                        "nombre_prov": str(row["nombre_prov"]) if row.get("nombre_prov") else None,
                        "nombre_dist": str(row["nombre_dist"]) if row.get("nombre_dist") else None,
                        "lon": round(float(row["lon"]), 5) if row.get("lon") is not None else None,
                        "lat": round(float(row["lat"]), 5) if row.get("lat") is not None else None,
                        "area_km2": (
                            round(float(row["area_km2"]), 2)
                            if row.get("area_km2") is not None
                            else None
                        ),
                        "pob_censada": agg.get("pob_censada"),
                        "hogares": agg.get("hogares"),
                        "viviendas_empadronadas": agg.get("viviendas_empadronadas"),
                        "source_mode": agg.get("source_mode", "oficial"),
                    }
                    entries.append(item)
                    if gid == "pais:PER":
                        totals_by_dataset[ds_id] = item
            entries.sort(key=lambda e: (e["geo_level"], e["codigo"]))
            by_dataset[ds_id] = entries

        territories_payload = {
            "generated_at": datetime.now(UTC).isoformat(),
            "release_id": container.settings.geoquipu_data_release,
            "all_geo_ids": sorted(all_geo_ids),
            "totals_by_dataset": totals_by_dataset,
            "by_dataset": by_dataset,
        }
        (generated_dir / "territories.json").write_text(
            json.dumps(territories_payload, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    finally:
        container.close()


def main() -> None:
    app = create_app(
        api_settings=ApiSettings(
            api_enable_clickhouse=False,
            api_enable_valkey=False,
        )
    )
    openapi = app.openapi()
    out_dir = ROOT_DIR / "apps" / "web" / "src" / "lib" / "api"
    out_dir.mkdir(parents=True, exist_ok=True)

    (out_dir / "openapi.json").write_text(
        json.dumps(openapi, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (out_dir / "types.ts").write_text(_render_types_ts(openapi), encoding="utf-8")
    (out_dir / "client.ts").write_text(_render_client_ts(), encoding="utf-8")
    (out_dir / "index.ts").write_text(
        "export * from './client';\nexport * from './types';\n",
        encoding="utf-8",
    )
    generated_dir = ROOT_DIR / "apps" / "web" / "src" / "lib" / "generated"
    _export_ssg_snapshots(generated_dir)
    print(f"Cliente OpenAPI + TS + instantáneas SSG generadas en {out_dir} y {generated_dir}")


if __name__ == "__main__":
    main()
