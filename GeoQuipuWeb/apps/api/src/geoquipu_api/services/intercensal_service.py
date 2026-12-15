"""Servicio de comparación intercensal armonizada [SPEC-02, SPEC-03 §2, IMPL-02]."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import polars as pl

from geoquipu_api.deps import AppContainer
from geoquipu_api.services.contracts import (
    IntercensalQueryRequest,
    IntercensalQueryResponse,
    IntercensalSummaryStats,
)
from geoquipu_api.telemetry import record_cache_event
from geoquipu_core import (
    AnalysisPreconditionFailedError,
    ComparabilityLevel,
    CrosswalkNotAvailableError,
    DatasetNotFoundError,
    GeoLevel,
    MetricNotAvailableError,
    MetricNotComparableError,
    MetricNotFoundError,
    evaluate_cell_quality,
    extract_ubigeo,
)
from geoquipu_harmonization import HarmonizedComparisonRow, apply_crosswalk
from geoquipu_semantic import MetricType, execute_metric_clickhouse


def _intercensal_cache_key(container: AppContainer, req: IntercensalQueryRequest) -> str:
    payload = {
        "release_id": container.settings.geoquipu_data_release,
        "req": req.model_dump(mode="json"),
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return f"geoquipu:intercensal:{digest}"


def _find_metric_crosswalk(
    container: AppContainer,
    dataset_a: str,
    dataset_b: str,
):
    for cw in container.catalog.metric_crosswalks.values():
        if cw.from_dataset == dataset_a and cw.to_dataset == dataset_b:
            return cw
    return None


def _matches_parent(geo_id: str, parent_geo_id: str | None) -> bool:
    if parent_geo_id is None or parent_geo_id == "pais:PER":
        return True
    ubigeo = extract_ubigeo(geo_id)
    p_ubigeo = extract_ubigeo(parent_geo_id)
    if ubigeo is None or p_ubigeo is None:
        return geo_id == parent_geo_id
    if parent_geo_id.startswith("dpto:"):
        return ubigeo.startswith(p_ubigeo[:2])
    if parent_geo_id.startswith("prov:"):
        return ubigeo.startswith(p_ubigeo[:4])
    return geo_id == parent_geo_id


def _aggregate_harmonized_rows(
    rows: list[HarmonizedComparisonRow],
    *,
    target_level: GeoLevel,
    years_elapsed: float,
    is_proportion: bool,
    min_cell: int,
) -> list[HarmonizedComparisonRow]:
    if target_level == GeoLevel.DISTRITO:
        return rows

    prefix_len = 2 if target_level == GeoLevel.DEPARTAMENTO else 4
    prefix_name = "dpto" if target_level == GeoLevel.DEPARTAMENTO else "prov"
    grouped: dict[str, list[float]] = {}
    for row in rows:
        ubigeo = extract_ubigeo(row.geo_id)
        if ubigeo is None:
            continue
        out_id = f"{prefix_name}:{ubigeo[:prefix_len]}"
        acc = grouped.setdefault(out_id, [0.0, 0.0, 0.0, 0.0])
        acc[0] += float(row.num_from or 0.0)
        acc[1] += float(row.den_from or 0.0)
        acc[2] += float(row.num_to or 0.0)
        acc[3] += float(row.den_to or 0.0)

    aggregated: list[HarmonizedComparisonRow] = []
    for out_id in sorted(grouped):
        n_f, d_f, n_t, d_t = grouped[out_id]
        sup_f, fl_f = evaluate_cell_quality(int(d_f), min_cell=min_cell)
        sup_t, fl_t = evaluate_cell_quality(int(d_t), min_cell=min_cell)
        flags = list(dict.fromkeys([*fl_f, *fl_t]))
        if sup_f or sup_t:
            aggregated.append(
                HarmonizedComparisonRow(geo_id=out_id, suppressed=True, quality_flags=flags)
            )
            continue
        val_f = (n_f / d_f) if d_f > 0.0 else None
        val_t = (n_t / d_t) if d_t > 0.0 else None
        delta_abs = (val_t - val_f) if (val_f is not None and val_t is not None) else None
        delta_pp = (delta_abs * 100.0) if (delta_abs is not None and is_proportion) else None
        cagr = (
            ((val_t / val_f) ** (1.0 / years_elapsed) - 1.0)
            if (val_f is not None and val_t is not None and val_f > 0.0 and val_t > 0.0)
            else None
        )
        aggregated.append(
            HarmonizedComparisonRow(
                geo_id=out_id,
                num_from=n_f,
                den_from=d_f,
                value_from=val_f,
                num_to=n_t,
                den_to=d_t,
                value_to=val_t,
                delta_abs=delta_abs,
                delta_pp=delta_pp,
                cagr=cagr,
                suppressed=False,
                quality_flags=flags,
            )
        )
    return aggregated


def _summarize_intercensal(
    container: AppContainer,
    dataset_b: str,
    rows: list[HarmonizedComparisonRow],
) -> IntercensalSummaryStats:
    valid = [r for r in rows if not r.suppressed]
    n_suppressed = sum(1 for r in rows if r.suppressed)

    deltas: list[float] = []
    for row in valid:
        delta_val = row.delta_pp if row.delta_pp is not None else row.delta_abs
        if delta_val is not None:
            deltas.append(float(delta_val))
    deltas.sort()
    cagrs = sorted(float(r.cagr) for r in valid if r.cagr is not None)

    def _median(vals: list[float]) -> float | None:
        if not vals:
            return None
        mid = len(vals) // 2
        if len(vals) % 2 == 1:
            return round(vals[mid], 6)
        return round((vals[mid - 1] + vals[mid]) / 2.0, 6)

    def _row_label(gid: str) -> str | None:
        entry = container.territory_index.get(dataset_b, gid)
        if entry is None and gid.startswith("harm:"):
            entry = container.territory_index.get(dataset_b, f"dist:{gid.split(':', 1)[1]}")
        return entry.nombre if entry else None

    ranked = sorted(
        valid,
        key=lambda r: float(
            r.delta_pp if r.delta_pp is not None else (r.delta_abs or 0.0)
        ),
        reverse=True,
    )
    top_gains = [
        {
            "geo_id": r.geo_id,
            "nombre": _row_label(r.geo_id),
            "value_from": round(r.value_from, 6) if r.value_from is not None else None,
            "value_to": round(r.value_to, 6) if r.value_to is not None else None,
            "delta_pp": round(r.delta_pp, 4) if r.delta_pp is not None else None,
            "cagr": round(r.cagr, 6) if r.cagr is not None else None,
        }
        for r in ranked[:5]
    ]
    top_declines = [
        {
            "geo_id": r.geo_id,
            "nombre": _row_label(r.geo_id),
            "value_from": round(r.value_from, 6) if r.value_from is not None else None,
            "value_to": round(r.value_to, 6) if r.value_to is not None else None,
            "delta_pp": round(r.delta_pp, 4) if r.delta_pp is not None else None,
            "cagr": round(r.cagr, 6) if r.cagr is not None else None,
        }
        for r in list(reversed(ranked[-5:]))
    ]

    return IntercensalSummaryStats(
        n_units=len(rows),
        n_valid=len(valid),
        n_suppressed=n_suppressed,
        median_delta_pp=_median(deltas),
        min_delta_pp=round(deltas[0], 6) if deltas else None,
        max_delta_pp=round(deltas[-1], 6) if deltas else None,
        median_cagr=_median(cagrs),
        top_gains=top_gains,
        top_declines=top_declines,
    )


def compare_intercensal(
    container: AppContainer,
    req: IntercensalQueryRequest,
) -> IntercensalQueryResponse:
    """Ejecuta una comparación intercensal armonizada garantizando comparabilidad y crosswalk."""
    if req.dataset_a not in container.catalog.censuses:
        raise DatasetNotFoundError(f"Operativo no encontrado: `{req.dataset_a}`.")
    if req.dataset_b not in container.catalog.censuses:
        raise DatasetNotFoundError(f"Operativo no encontrado: `{req.dataset_b}`.")
    if req.metric_canonical_id not in container.catalog.metrics:
        raise MetricNotFoundError(f"Métrica no encontrada: `{req.metric_canonical_id}`.")

    if req.geo_level not in {GeoLevel.DISTRITO, GeoLevel.PROVINCIA, GeoLevel.DEPARTAMENTO}:
        raise AnalysisPreconditionFailedError(
            "La armonización intercensal solo está habilitada desde nivel distrital "
            "hasta departamental."
        )

    cw_spec = _find_metric_crosswalk(container, req.dataset_a, req.dataset_b)
    if cw_spec is None:
        raise CrosswalkNotAvailableError(
            f"No existe crosswalk conceptual declarado para `{req.dataset_a} → {req.dataset_b}`."
        )

    cw_entry = next(
        (e for e in cw_spec.entries if e.metric_id == req.metric_canonical_id),
        None,
    )
    if cw_entry is None:
        raise MetricNotComparableError(
            f"La métrica `{req.metric_canonical_id}` no cuenta con entrada de comparabilidad "
            f"en `{cw_spec.crosswalk_id}`."
        )
    if cw_entry.comparability == ComparabilityLevel.NO_COMPARABLE:
        raise MetricNotComparableError(
            cw_entry.advertencia_usuario or cw_entry.motivo,
            extensions={
                "metric_id": req.metric_canonical_id,
                "crosswalk_id": cw_spec.crosswalk_id,
                "comparability": ComparabilityLevel.NO_COMPARABLE.value,
                "motivo": cw_entry.motivo,
                "nota_ids": list(cw_entry.nota_ids),
            },
        )

    metric = container.catalog.metrics[req.metric_canonical_id]
    avail_a = metric.datasets.get(req.dataset_a)
    avail_b = metric.datasets.get(req.dataset_b)
    if avail_a is None or not avail_a.disponible:
        raise MetricNotAvailableError(
            avail_a.motivo_no_disponible
            if avail_a and avail_a.motivo_no_disponible
            else f"Métrica `{metric.metric_id}` no disponible en `{req.dataset_a}`."
        )
    if avail_b is None or not avail_b.disponible:
        raise MetricNotAvailableError(
            avail_b.motivo_no_disponible
            if avail_b and avail_b.motivo_no_disponible
            else f"Métrica `{metric.metric_id}` no disponible en `{req.dataset_b}`."
        )

    cache_key = _intercensal_cache_key(container, req)
    cached = container.state_backend.get_json(cache_key)
    if cached is not None:
        record_cache_event("hit")
        return IntercensalQueryResponse.model_validate(cached)
    record_cache_event("miss")

    crosswalk_df = container.load_crosswalk()
    if crosswalk_df is None or crosswalk_df.height == 0:
        raise CrosswalkNotAvailableError(
            "La tabla territorial `ubigeo_crosswalk` no está disponible en el release."
        )

    if container.clickhouse_client is None:
        raise AnalysisPreconditionFailedError(
            "ClickHouse no está disponible para extraer series intercensales."
        )

    parent_sql_filter = (
        req.parent_geo_id
        if req.parent_geo_id and req.parent_geo_id.startswith("prov:")
        else None
    )
    res_a = execute_metric_clickhouse(
        container.catalog,
        container.clickhouse_client,
        req.dataset_a,
        req.metric_canonical_id,
        GeoLevel.DISTRITO,
        parent_sql_filter,
        mode="aggregated",
        release_id=container.settings.geoquipu_data_release,
        min_cell=container.settings.geoquipu_min_cell,
    )
    res_b = execute_metric_clickhouse(
        container.catalog,
        container.clickhouse_client,
        req.dataset_b,
        req.metric_canonical_id,
        GeoLevel.DISTRITO,
        parent_sql_filter,
        mode="aggregated",
        release_id=container.settings.geoquipu_data_release,
        min_cell=container.settings.geoquipu_min_cell,
    )

    def _to_df(rows: list[Any]) -> pl.DataFrame:
        recs = [
            {
                "geo_id": r.geo_id,
                "num": float(r.num or 0.0),
                "den": float(r.den or 0.0),
            }
            for r in rows
            if not r.suppressed and r.den is not None
        ]
        if not recs:
            return pl.DataFrame(
                schema={"geo_id": pl.String, "num": pl.Float64, "den": pl.Float64}
            )
        return pl.DataFrame(recs)

    census_a = container.catalog.censuses[req.dataset_a]
    census_b = container.catalog.censuses[req.dataset_b]
    harm = apply_crosswalk(
        _to_df(res_a.rows),
        _to_df(res_b.rows),
        crosswalk_df,
        crosswalk_id=cw_spec.crosswalk_id,
        from_dataset_id=req.dataset_a,
        to_dataset_id=req.dataset_b,
        metric_id=req.metric_canonical_id,
        from_date=census_a.fecha_referencia,
        to_date=census_b.fecha_referencia,
        comparability=cw_entry.comparability,
        mode=req.mode,
        weight_col=req.weight_col,
        is_proportion=(metric.type == MetricType.PROPORTION),
        min_cell=container.settings.geoquipu_min_cell,
        crosswalk_warning=cw_entry.advertencia_usuario,
        metric_version=metric.version,
        catalog_version=container.catalog.catalog_version,
        release_id=container.settings.geoquipu_data_release,
        citation=f"{census_a.citacion} | {census_b.citacion}",
    )

    filtered_rows = [r for r in harm.rows if _matches_parent(r.geo_id, req.parent_geo_id)]
    if req.geo_level != GeoLevel.DISTRITO:
        filtered_rows = _aggregate_harmonized_rows(
            filtered_rows,
            target_level=req.geo_level,
            years_elapsed=harm.years_elapsed,
            is_proportion=(metric.type == MetricType.PROPORTION),
            min_cell=container.settings.geoquipu_min_cell,
        )

    provenance = harm.provenance.model_copy(
        update={
            "geo_level": req.geo_level.value,
            "territory_scope": req.parent_geo_id or "pais:PER",
            "n_units": len(filtered_rows),
            "n_units_suppressed": sum(1 for r in filtered_rows if r.suppressed),
        }
    )
    if not filtered_rows and (
        census_a.microdata_status == "pending_offline_bundle"
        or census_b.microdata_status == "pending_offline_bundle"
    ):
        provenance.warnings.append(
            "Los operativos seleccionados están en estado `pending_offline_bundle`; "
            "no hay filas materializadas en `metric_agregados` para calcular la serie intercensal."
        )

    summary = _summarize_intercensal(container, req.dataset_b, filtered_rows)
    response = IntercensalQueryResponse(
        crosswalk_id=harm.crosswalk_id,
        metric_id=harm.metric_id,
        dataset_a=req.dataset_a,
        dataset_b=req.dataset_b,
        mode=req.mode,
        comparability=harm.comparability,
        years_elapsed=harm.years_elapsed,
        rows=filtered_rows,
        summary=summary,
        provenance=provenance,
    )
    container.state_backend.set_json(
        cache_key,
        response.model_dump(mode="json"),
        ttl_seconds=container.api_settings.api_cache_ttl_seconds,
    )
    return response
