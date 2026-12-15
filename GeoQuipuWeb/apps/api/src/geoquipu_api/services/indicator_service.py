"""Consulta certificada de métricas sobre un operativo único (`metric_agregados`) [SPEC-03 §2]."""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass, field
from typing import Any

from geoquipu_api.arrow_codec import ARROW_STREAM_MEDIA_TYPE, serialize_arrow_stream
from geoquipu_api.deps import AppContainer
from geoquipu_api.services.contracts import (
    IndicatorQueryRequest,
    IndicatorQueryResponse,
    IndicatorRow,
    IndicatorSummaryStats,
)
from geoquipu_api.services.official_aggregates_service import fetch_official_aggregate_series
from geoquipu_api.services.safe_sql_service import execute_safe_sql
from geoquipu_api.telemetry import record_cache_event
from geoquipu_core import (
    AnalysisContext,
    AnalysisPreconditionFailedError,
    AnalysisProvenance,
    DatasetNotFoundError,
)
from geoquipu_semantic import (
    MetricQueryResult,
    MetricSpec,
    compile_metric,
    execute_metric_clickhouse,
)
from geoquipu_stats_classic import EmpiricalBayesParams, empirical_bayes


def _indicator_cache_key(container: AppContainer, req: IndicatorQueryRequest) -> str:
    payload = {
        "release_id": container.settings.geoquipu_data_release,
        "req": req.model_dump(mode="json"),
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return f"geoquipu:ind:{digest}"


def _quantile_sorted(sorted_vals: list[float], q: float) -> float | None:
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return round(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac, 6)


def _summarize_indicator_rows(rows: list[IndicatorRow]) -> IndicatorSummaryStats:
    valid_rows = [r for r in rows if not r.suppressed and r.display_value is not None]
    n_suppressed = sum(1 for r in rows if r.suppressed)
    vals = sorted(float(r.display_value) for r in valid_rows if r.display_value is not None)

    ranked = sorted(
        valid_rows,
        key=lambda r: float(r.display_value) if r.display_value is not None else float("-inf"),
        reverse=True,
    )
    top_5 = [
        {
            "geo_id": r.geo_id,
            "nombre": r.nombre,
            "value": round(r.value, 6) if r.value is not None else None,
            "display_value": round(r.display_value, 4) if r.display_value is not None else None,
            "den": r.den,
        }
        for r in ranked[:5]
    ]
    bottom_5 = [
        {
            "geo_id": r.geo_id,
            "nombre": r.nombre,
            "value": round(r.value, 6) if r.value is not None else None,
            "display_value": round(r.display_value, 4) if r.display_value is not None else None,
            "den": r.den,
        }
        for r in list(reversed(ranked[-5:]))
    ]
    return IndicatorSummaryStats(
        n_units=len(rows),
        n_valid=len(valid_rows),
        n_suppressed=n_suppressed,
        min_value=round(vals[0], 6) if vals else None,
        q25_value=_quantile_sorted(vals, 0.25),
        median_value=_quantile_sorted(vals, 0.50),
        q75_value=_quantile_sorted(vals, 0.75),
        max_value=round(vals[-1], 6) if vals else None,
        top_5=top_5,
        bottom_5=bottom_5,
    )


def _apply_optional_empirical_bayes(
    *,
    container: AppContainer,
    metric: MetricSpec,
    req: IndicatorQueryRequest,
    rows: list[IndicatorRow],
    provenance: AnalysisProvenance,
) -> list[IndicatorRow]:
    if "empirical_bayes" not in req.methods:
        return rows
    valid_inputs = [
        {
            "geo_id": r.geo_id,
            "nombre": r.nombre,
            "parent_geo_id": r.parent_geo_id or "nacional",
            "num": float(r.num),
            "den": float(r.den),
        }
        for r in rows
        if not r.suppressed and r.num is not None and r.den is not None and r.den > 0.0
    ]
    if len(valid_inputs) < 2:
        return rows

    eb_res = empirical_bayes(
        valid_inputs,
        EmpiricalBayesParams(by_parent=True, per=1.0),
        context=AnalysisContext(
            release_id=container.settings.geoquipu_data_release,
            catalog_version=container.catalog.catalog_version,
            dataset_id=req.dataset_id,
            metric_id=req.metric_id,
            metric_version=metric.version,
            geo_level=req.geo_level.value,
            territory_scope=req.parent_geo_id or "pais:PER",
            source_table=provenance.source_table,
            citation=provenance.citation,
            min_cell=container.settings.geoquipu_min_cell,
        ),
    )
    eb_by_id = {r.geo_id: r.eb_rate for r in eb_res.values if not r.suppressed}
    if "empirical_bayes" not in provenance.statistical_methods:
        provenance.statistical_methods.append("empirical_bayes")
    provenance.warnings.extend(w for w in eb_res.warnings if w not in provenance.warnings)

    return [row.model_copy(update={"eb_value": eb_by_id.get(row.geo_id)}) for row in rows]


@dataclass(slots=True)
class _CachedIndicatorArtifact:
    """Artefacto L1 pre-validado con serialización diferida e inmutable de Arrow IPC / JSON."""

    response: IndicatorQueryResponse
    envelope: dict[str, Any]
    arrow_bytes: bytes | None = None
    json_bytes: bytes | None = None
    render_lock: threading.Lock = field(default_factory=threading.Lock)


def _build_indicator_envelope(response: IndicatorQueryResponse) -> dict[str, Any]:
    return {
        "dataset_id": response.dataset_id,
        "metric_id": response.metric_id,
        "geo_level": response.geo_level.value,
        "unit": response.unit,
        "display_multiplier": response.display_multiplier,
        "summary": response.summary.model_dump(mode="json"),
        "provenance": response.provenance.model_dump(mode="json"),
        "query_hash": response.query_hash,
    }


_OFFICIAL_INDICATOR_FIELDS: dict[str, tuple[str, str]] = {
    "agg_pob_censada": ("pob_censada", "persons"),
    "agg_hogares": ("hogares", "households"),
    "agg_viviendas_empadronadas": ("viviendas_empadronadas", "count"),
}


def _resolve_official_indicator_response(
    container: AppContainer,
    req: IndicatorQueryRequest,
    *,
    agg_field: str,
    unit_label: str,
) -> IndicatorQueryResponse:
    raw_rows, provenance = fetch_official_aggregate_series(
        container,
        dataset_id=req.dataset_id,
        geo_level=req.geo_level,
        agg_field=agg_field,
        parent_geo_id=req.parent_geo_id,
    )
    rows = [
        IndicatorRow(
            geo_id=str(r["geo_id"]),
            parent_geo_id=r.get("parent_geo_id"),
            nombre=r.get("nombre"),
            num=r.get("num"),
            den=r.get("den"),
            value=r.get("num") if not r.get("suppressed") else None,
            display_value=r.get("num") if not r.get("suppressed") else None,
            ci_low=None,
            ci_high=None,
            suppressed=bool(r.get("suppressed")),
            quality_flags=list(r.get("quality_flags") or []),
        )
        for r in raw_rows
    ]
    summary = _summarize_indicator_rows(rows)
    return IndicatorQueryResponse(
        dataset_id=req.dataset_id,
        metric_id=req.metric_id,
        geo_level=req.geo_level,
        unit=unit_label,
        display_multiplier=1.0,
        rows=rows,
        summary=summary,
        provenance=provenance,
        query_hash=_indicator_cache_key(container, req),
    )


def _resolve_indicator_artifact(
    container: AppContainer,
    req: IndicatorQueryRequest,
) -> _CachedIndicatorArtifact:
    if req.dataset_id not in container.catalog.censuses:
        raise DatasetNotFoundError(f"Operativo no encontrado: `{req.dataset_id}`.")

    official_spec = _OFFICIAL_INDICATOR_FIELDS.get(req.metric_id)
    if official_spec is not None:
        cache_key = _indicator_cache_key(container, req)
        hot_key = f"{id(container.state_backend)}:{cache_key}"
        ttl = container.api_settings.api_cache_ttl_seconds
        hot_hit = container.hot_cache.get(hot_key)
        if isinstance(hot_hit, _CachedIndicatorArtifact):
            record_cache_event("hit")
            return hot_hit
        response = _resolve_official_indicator_response(
            container,
            req,
            agg_field=official_spec[0],
            unit_label=official_spec[1],
        )
        artifact = _CachedIndicatorArtifact(
            response=response,
            envelope=_build_indicator_envelope(response),
        )
        container.hot_cache.set(hot_key, artifact, ttl_seconds=ttl)
        return artifact

    compiled = compile_metric(
        container.catalog,
        req.dataset_id,
        req.metric_id,
        req.geo_level,
        req.parent_geo_id,
        dialect="clickhouse",
        mode=req.mode,
    )

    cache_key = _indicator_cache_key(container, req)
    hot_key = f"{id(container.state_backend)}:{cache_key}"
    ttl = container.api_settings.api_cache_ttl_seconds
    hot_hit = container.hot_cache.get(hot_key)
    if isinstance(hot_hit, _CachedIndicatorArtifact):
        record_cache_event("hit")
        return hot_hit

    cached = container.state_backend.get_json(cache_key)
    if cached is not None:
        record_cache_event("hit")
        response = IndicatorQueryResponse.model_validate(cached)
        artifact = _CachedIndicatorArtifact(
            response=response,
            envelope=_build_indicator_envelope(response),
        )
        container.hot_cache.set(hot_key, artifact, ttl_seconds=ttl)
        return artifact
    record_cache_event("miss")

    if container.clickhouse_client is None:
        raise AnalysisPreconditionFailedError(
            "ClickHouse no está disponible para ejecutar consultas sobre el catálogo semántico."
        )

    result: MetricQueryResult = execute_metric_clickhouse(
        container.catalog,
        container.clickhouse_client,
        req.dataset_id,
        req.metric_id,
        req.geo_level,
        req.parent_geo_id,
        mode=req.mode,
        release_id=container.settings.geoquipu_data_release,
        min_cell=container.settings.geoquipu_min_cell,
    )

    metric = container.catalog.metrics[req.metric_id]
    census = container.catalog.censuses[req.dataset_id]
    provenance = result.provenance.model_copy(deep=True)
    if not result.rows and census.microdata_status == "pending_offline_bundle":
        msg = (
            f"El operativo `{req.dataset_id}` se encuentra en estado `pending_offline_bundle`; "
            "aún no hay filas materializadas en `metric_agregados` para esta métrica."
        )
        if msg not in provenance.warnings:
            provenance.warnings.append(msg)

    enriched_rows: list[IndicatorRow] = []
    for cell in result.rows:
        entry = container.territory_index.get(req.dataset_id, cell.geo_id)
        enriched_rows.append(
            IndicatorRow(
                geo_id=cell.geo_id,
                parent_geo_id=cell.parent_geo_id,
                nombre=entry.nombre if entry else None,
                num=cell.num,
                den=cell.den,
                value=cell.value,
                display_value=cell.display_value,
                ci_low=cell.ci_low,
                ci_high=cell.ci_high,
                suppressed=cell.suppressed,
                quality_flags=list(cell.quality_flags),
            )
        )

    enriched_rows = _apply_optional_empirical_bayes(
        container=container,
        metric=metric,
        req=req,
        rows=enriched_rows,
        provenance=provenance,
    )
    summary = _summarize_indicator_rows(enriched_rows)

    response = IndicatorQueryResponse(
        dataset_id=result.dataset_id,
        metric_id=result.metric_id,
        geo_level=result.geo_level,
        unit=result.unit,
        display_multiplier=result.display_multiplier,
        rows=enriched_rows,
        summary=summary,
        provenance=provenance,
        query_hash=compiled.query_hash,
    )
    container.state_backend.set_json(
        cache_key,
        response.model_dump(mode="json"),
        ttl_seconds=ttl,
    )
    artifact = _CachedIndicatorArtifact(
        response=response,
        envelope=_build_indicator_envelope(response),
    )
    container.hot_cache.set(hot_key, artifact, ttl_seconds=ttl)
    return artifact


def query_indicator(container: AppContainer, req: IndicatorQueryRequest) -> IndicatorQueryResponse:
    """Compila y ejecuta una consulta de métrica certificada sobre un único operativo."""
    return _resolve_indicator_artifact(container, req).response


def _render_artifact_bytes(
    artifact: _CachedIndicatorArtifact,
    *,
    accept_json: bool,
) -> tuple[bytes, str]:
    if accept_json:
        if artifact.json_bytes is None:
            rendered = artifact.response.model_dump_json().encode("utf-8")
            with artifact.render_lock:
                if artifact.json_bytes is None:
                    artifact.json_bytes = rendered
        return (artifact.json_bytes, "application/json")

    if artifact.arrow_bytes is None:
        rendered_arrow = serialize_arrow_stream(
            artifact.response.rows,
            envelope_metadata=artifact.envelope,
        )
        with artifact.render_lock:
            if artifact.arrow_bytes is None:
                artifact.arrow_bytes = rendered_arrow
    return (artifact.arrow_bytes, ARROW_STREAM_MEDIA_TYPE)


def try_get_cached_indicator_http_payload(
    container: AppContainer,
    req: IndicatorQueryRequest,
    *,
    accept_json: bool,
) -> tuple[bytes, str] | None:
    """Devuelve bytes pre-renderizados si ya están listos en caché L1 sin bloquear el event loop."""
    if req.dataset_id not in container.catalog.censuses:
        return None
    if req.metric_id not in _OFFICIAL_INDICATOR_FIELDS:
        compile_metric(
            container.catalog,
            req.dataset_id,
            req.metric_id,
            req.geo_level,
            req.parent_geo_id,
            dialect="clickhouse",
            mode=req.mode,
        )
    hot_key = f"{id(container.state_backend)}:{_indicator_cache_key(container, req)}"
    artifact = container.hot_cache.get(hot_key)
    if not isinstance(artifact, _CachedIndicatorArtifact):
        return None
    ready = artifact.json_bytes if accept_json else artifact.arrow_bytes
    if ready is None:
        return None
    record_cache_event("hit")
    return (ready, "application/json" if accept_json else ARROW_STREAM_MEDIA_TYPE)


def query_indicator_http_payload(
    container: AppContainer,
    req: IndicatorQueryRequest,
    *,
    accept_json: bool,
) -> tuple[bytes, str]:
    """Devuelve bytes listos de Arrow IPC o JSON aprovechando la caché L1 de artefactos."""
    artifact = _resolve_indicator_artifact(container, req)
    return _render_artifact_bytes(artifact, accept_json=accept_json)


__all__ = [
    "execute_safe_sql",
    "fetch_official_aggregate_series",
    "query_indicator",
    "query_indicator_http_payload",
    "try_get_cached_indicator_http_payload",
]
