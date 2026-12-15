"""Servicios de apoyo a decisiones (ranking, benchmarking y ficha censal 2017↔2025) [SPEC-03]."""

from __future__ import annotations

from typing import Any, Literal

from geoquipu_api.deps import AppContainer
from geoquipu_api.services.contracts import (
    BenchmarkReference,
    DecisionBriefMetricEntry,
    DecisionBriefRequest,
    DecisionBriefResponse,
    DecisionTrustInfo,
    IndicatorQueryRequest,
    IntercensalQueryRequest,
    RankedTerritoryItem,
    TerritoryBenchmarkRequest,
    TerritoryBenchmarkResponse,
    TerritoryRankRequest,
    TerritoryRankResponse,
)
from geoquipu_api.services.indicator_service import query_indicator
from geoquipu_api.services.intercensal_service import compare_intercensal
from geoquipu_api.services.plain_caveats import format_plain_metric_value, translate_quality_flags
from geoquipu_core import (
    AnalysisPreconditionFailedError,
    AnalysisProvenance,
    DatasetNotFoundError,
    GeoLevel,
    GeoQuipuError,
    HarmonizationMode,
    MetricNotFoundError,
    QualityFlag,
    parse_geo_id,
)

_UNRELIABLE_FLAGS: frozenset[QualityFlag] = frozenset(
    {QualityFlag.LOW_RELIABILITY, QualityFlag.CV_NO_CONFIABLE, QualityFlag.SUPPRESSED}
)

_DEFAULT_BRIEF_CENSUS_METRICS: tuple[str, ...] = (
    "viv_agua_red_publica",
    "viv_electricidad_red_publica",
    "hog_internet",
    "pob_analfabetismo_15mas",
)


def _to_dpto_geo_id(geo_id: str) -> str | None:
    if not geo_id or geo_id == "pais:PER":
        return None
    try:
        parsed = parse_geo_id(geo_id)
        if parsed.ccdd:
            code = "15" if parsed.ccdd in {"26", "27"} else parsed.ccdd
            return f"dpto:{code}"
    except ValueError:
        pass
    return None


def _resolve_sort_direction(
    goal: Literal["highest_need", "best_performing", "highest", "lowest"],
    polarity: str,
) -> Literal["desc", "asc"]:
    if goal == "highest":
        return "desc"
    if goal == "lowest":
        return "asc"
    if goal == "highest_need":
        return "asc" if polarity == "higher_is_better" else "desc"
    # best_performing
    return "desc" if polarity == "higher_is_better" else "asc"


def _scale_bound(raw: float | None, multiplier: float, unit: str) -> float | None:
    if raw is None:
        return None
    if unit == "percent" and abs(raw) <= 1.0:
        return round(raw * multiplier, 4)
    return round(raw, 4)


def _compare_intervals(
    focus_val: float | None,
    focus_lo: float | None,
    focus_hi: float | None,
    ref_val: float | None,
    ref_lo: float | None,
    ref_hi: float | None,
) -> Literal["above_reference", "below_reference", "indistinguishable", "unavailable"]:
    if focus_val is None or ref_val is None:
        return "unavailable"
    if (
        focus_lo is not None
        and focus_hi is not None
        and ref_lo is not None
        and ref_hi is not None
    ):
        if focus_lo > ref_hi:
            return "above_reference"
        if focus_hi < ref_lo:
            return "below_reference"
        return "indistinguishable"
    if abs(focus_val - ref_val) < 1e-6:
        return "indistinguishable"
    return "above_reference" if focus_val > ref_val else "below_reference"


def _resolve_territory_name(container: AppContainer, dataset_id: str, geo_id: str) -> str:
    if geo_id == "pais:PER":
        return "Perú"
    for ds_cand in (dataset_id, "censo_2025", "censo_2017"):
        entry = container.territory_index.get(ds_cand, geo_id)
        if entry is not None:
            return entry.nombre
    return geo_id


def rank_territories(
    container: AppContainer,
    req: TerritoryRankRequest,
) -> TerritoryRankResponse:
    """Rankea territorios filtrando unidades suprimidas o de baja confiabilidad [SPEC-03]."""
    ds_spec = container.catalog.get_census(req.dataset_id)
    if ds_spec is None:
        raise DatasetNotFoundError(f"Operativo no encontrado: `{req.dataset_id}`.")
    metric = container.catalog.get_metric(req.metric_id)
    if metric is None:
        raise MetricNotFoundError(f"Métrica no encontrada: `{req.metric_id}`.")

    sort_dir = _resolve_sort_direction(req.goal, metric.polarity.value)
    reverse = sort_dir == "desc"

    raw_rows: list[dict[str, Any]] = []
    unit = metric.unit.value
    mult = metric.display_multiplier
    resolved_level = req.geo_level
    level_adjusted = False
    ref_val: float | None = None
    ref_label = "Mediana del ámbito"
    extra_warnings: list[str] = []

    ind = query_indicator(
        container,
        IndicatorQueryRequest(
            dataset_id=req.dataset_id,
            metric_id=req.metric_id,
            geo_level=req.geo_level,
            parent_geo_id=req.parent_geo_id,
            methods=["wilson_ci"],
        ),
    )
    if ind.summary.median_value is not None:
        ref_val = round(ind.summary.median_value, 4)
    provenance = ind.provenance
    for r in ind.rows:
        raw_rows.append(
            {
                "geo_id": r.geo_id,
                "nombre": r.nombre
                or _resolve_territory_name(container, req.dataset_id, r.geo_id),
                "display_value": r.display_value,
                "ci_low": _scale_bound(r.ci_low, mult, unit),
                "ci_high": _scale_bound(r.ci_high, mult, unit),
                "suppressed": r.suppressed,
                "quality_flags": list(r.quality_flags),
            }
        )

    excluded_suppressed = 0
    excluded_unreliable = 0
    eligible: list[dict[str, Any]] = []
    all_flags: list[QualityFlag] = []

    for row in raw_rows:
        flags: list[QualityFlag] = list(row["quality_flags"])
        all_flags.extend(flags)
        if row["suppressed"] or row["display_value"] is None:
            excluded_suppressed += 1
            continue
        is_unreliable = any(f in _UNRELIABLE_FLAGS for f in flags)
        if req.exclude_unreliable and is_unreliable:
            excluded_unreliable += 1
            continue
        eligible.append(row)

    # Si todos quedaron filtrados por baja confiabilidad, reintenta sin excluirlos con advertencia
    if not eligible and excluded_unreliable > 0 and req.exclude_unreliable:
        extra_warnings.append(
            "No hubo territorios con muestra grande; se muestran resultados con pocos casos "
            "como referencia aproximada."
        )
        eligible = [
            r for r in raw_rows if not r["suppressed"] and r["display_value"] is not None
        ]
        excluded_unreliable = 0

    ordered = sorted(
        eligible,
        key=lambda r: float(r["display_value"]),
        reverse=reverse,
    )[: req.limit]

    items: list[RankedTerritoryItem] = []
    for idx, row in enumerate(ordered, start=1):
        val = round(float(row["display_value"]), 4)
        gap = round(val - ref_val, 4) if ref_val is not None else None
        row_trust = translate_quality_flags(
            row["quality_flags"],
            dataset_kind=ds_spec.dataset_kind,
            level_adjusted=level_adjusted,
        )
        items.append(
            RankedTerritoryItem(
                rank=idx,
                geo_id=str(row["geo_id"]),
                nombre=str(row["nombre"]),
                display_value=val,
                ci_low=row["ci_low"],
                ci_high=row["ci_high"],
                gap_vs_reference=gap,
                quality_flags=list(row["quality_flags"]),
                trust_level=row_trust.trust_level,
            )
        )

    if excluded_unreliable > 0:
        extra_warnings.append(
            f"Se excluyeron {excluded_unreliable} territorios con muestra muy pequeña o baja "
            "confiabilidad para evitar distorsiones en el ranking."
        )

    trust_summary = translate_quality_flags(
        all_flags,
        dataset_kind=ds_spec.dataset_kind,
        level_adjusted=level_adjusted,
        extra_warnings=extra_warnings,
    )

    if items:
        top_item = items[0]
        top_fmt = format_plain_metric_value(top_item.display_value, unit)
        ref_fmt = format_plain_metric_value(ref_val, unit)
        plain_summary = (
            f"En {metric.nombre_corto} ({ds_spec.nombre_corto}, nivel {resolved_level.value}), "
            f"encabeza {top_item.nombre} con {top_fmt}"
            + (f" frente a {ref_fmt} ({ref_label})." if ref_val is not None else ".")
        )
    else:
        plain_summary = (
            f"No hay datos materializados suficientes para rankear {metric.nombre_corto} "
            f"en {ds_spec.nombre_corto}."
        )

    return TerritoryRankResponse(
        dataset_id=req.dataset_id,
        dataset_kind=ds_spec.dataset_kind,
        metric_id=req.metric_id,
        metric_name=metric.nombre_corto,
        unit=unit,
        requested_geo_level=req.geo_level,
        resolved_geo_level=resolved_level,
        level_adjusted=level_adjusted,
        goal=req.goal,
        sort_direction=sort_dir,
        reference_label=ref_label,
        reference_value=ref_val,
        excluded_unreliable_count=excluded_unreliable,
        excluded_suppressed_count=excluded_suppressed,
        items=items,
        plain_summary=plain_summary,
        trust=DecisionTrustInfo(
            trust_level=trust_summary.trust_level,
            badge_label=trust_summary.badge_label,
            plain_warnings=trust_summary.plain_warnings,
        ),
        provenance=provenance,
    )


def benchmark_territory(
    container: AppContainer,
    req: TerritoryBenchmarkRequest,
) -> TerritoryBenchmarkResponse:
    """Compara un territorio contra su provincia, departamento y promedio nacional [SPEC-03]."""
    ds_spec = container.catalog.get_census(req.dataset_id)
    if ds_spec is None:
        raise DatasetNotFoundError(f"Operativo no encontrado: `{req.dataset_id}`.")
    metric = container.catalog.get_metric(req.metric_id)
    if metric is None:
        raise MetricNotFoundError(f"Métrica no encontrada: `{req.metric_id}`.")

    parsed = parse_geo_id(req.focus_geo_id)
    requested_level = parsed.geo_level
    unit = metric.unit.value
    mult = metric.display_multiplier

    # Flujo censal jerárquico (distrito / provincia / departamento / país)
    if requested_level not in {
        GeoLevel.PAIS,
        GeoLevel.DEPARTAMENTO,
        GeoLevel.PROVINCIA,
        GeoLevel.DISTRITO,
    }:
        raise AnalysisPreconditionFailedError(
            "El benchmarking territorial soporta niveles pais..distrito "
            f"(recibido `{requested_level.value}`)."
        )

    ind_focus = query_indicator(
        container,
        IndicatorQueryRequest(
            dataset_id=req.dataset_id,
            metric_id=req.metric_id,
            geo_level=requested_level,
            methods=["wilson_ci"],
        ),
    )
    f_row = next((r for r in ind_focus.rows if r.geo_id == req.focus_geo_id), None)
    focus_val = f_row.display_value if f_row and not f_row.suppressed else None
    focus_lo = _scale_bound(f_row.ci_low, mult, unit) if f_row and not f_row.suppressed else None
    focus_hi = _scale_bound(f_row.ci_high, mult, unit) if f_row and not f_row.suppressed else None
    focus_flags = list(f_row.quality_flags) if f_row else []
    focus_name = (
        f_row.nombre
        if f_row and f_row.nombre
        else _resolve_territory_name(container, req.dataset_id, req.focus_geo_id)
    )

    refs = []
    hierarchy_targets: list[tuple[GeoLevel, str]] = []
    if requested_level == GeoLevel.DISTRITO and parsed.provincia:
        hierarchy_targets.append((GeoLevel.PROVINCIA, f"prov:{parsed.provincia}"))
    if requested_level in {GeoLevel.DISTRITO, GeoLevel.PROVINCIA} and parsed.ccdd:
        dpto_gid = f"dpto:{parsed.ccdd}"
        if container.territory_index.get(req.dataset_id, dpto_gid) is not None:
            hierarchy_targets.append((GeoLevel.DEPARTAMENTO, dpto_gid))
    if requested_level != GeoLevel.PAIS:
        hierarchy_targets.append((GeoLevel.PAIS, "pais:PER"))

    for ref_lvl, ref_gid in hierarchy_targets:
        ind_ref = query_indicator(
            container,
            IndicatorQueryRequest(
                dataset_id=req.dataset_id,
                metric_id=req.metric_id,
                geo_level=ref_lvl,
                methods=["wilson_ci"],
            ),
        )
        r_row = next((r for r in ind_ref.rows if r.geo_id == ref_gid), None)
        r_val = r_row.display_value if r_row and not r_row.suppressed else None
        r_lo = _scale_bound(r_row.ci_low, mult, unit) if r_row and not r_row.suppressed else None
        r_hi = _scale_bound(r_row.ci_high, mult, unit) if r_row and not r_row.suppressed else None
        delta = (
            round(focus_val - r_val, 4)
            if (focus_val is not None and r_val is not None)
            else None
        )
        refs.append(
            BenchmarkReference(
                geo_level=ref_lvl.value,
                geo_id=ref_gid,
                nombre=(
                    r_row.nombre
                    if r_row and r_row.nombre
                    else _resolve_territory_name(container, req.dataset_id, ref_gid)
                ),
                display_value=r_val,
                ci_low=r_lo,
                ci_high=r_hi,
                delta_vs_ref=delta,
                comparison_status=_compare_intervals(
                    focus_val, focus_lo, focus_hi, r_val, r_lo, r_hi
                ),
            )
        )

    trust_c = translate_quality_flags(
        focus_flags,
        dataset_kind="censo",
        extra_warnings=ind_focus.provenance.warnings,
    )
    plain_summary = _build_benchmark_plain_text(
        metric_name=metric.nombre_corto,
        unit=unit,
        focus_name=focus_name,
        focus_val=focus_val,
        refs=refs,
    )
    return TerritoryBenchmarkResponse(
        dataset_id=req.dataset_id,
        dataset_kind="censo",
        metric_id=req.metric_id,
        metric_name=metric.nombre_corto,
        unit=unit,
        focus_geo_id=req.focus_geo_id,
        focus_nombre=focus_name,
        requested_geo_level=requested_level,
        resolved_geo_level=requested_level,
        level_adjusted=False,
        focus_value=focus_val,
        ci_low=focus_lo,
        ci_high=focus_hi,
        references=refs,
        plain_summary=plain_summary,
        trust=DecisionTrustInfo(
            trust_level=trust_c.trust_level,
            badge_label=trust_c.badge_label,
            plain_warnings=trust_c.plain_warnings,
        ),
        provenance=ind_focus.provenance,
    )


def _build_benchmark_plain_text(
    *,
    metric_name: str,
    unit: str,
    focus_name: str,
    focus_val: float | None,
    refs: list[BenchmarkReference],
) -> str:
    if focus_val is None:
        return f"No hay un valor confiable disponible para {metric_name} en {focus_name}."
    base = f"En {focus_name}, {metric_name} es {format_plain_metric_value(focus_val, unit)}"
    valid_refs = [r for r in refs if r.display_value is not None]
    if not valid_refs:
        return f"{base}."
    parts = [f"{r.nombre}: {format_plain_metric_value(r.display_value, unit)}" for r in valid_refs]
    return f"{base} (referencia — {', '.join(parts)})."


def build_decision_brief(
    container: AppContainer,
    req: DecisionBriefRequest,
) -> DecisionBriefResponse:
    """Arma una ficha multidimensional de decisión sobre Censos 2017 y 2025."""
    parsed = parse_geo_id(req.focus_geo_id)
    focus_name = _resolve_territory_name(container, req.dataset_id, req.focus_geo_id)
    dpto_gid = _to_dpto_geo_id(req.focus_geo_id)
    dpto_name = (
        _resolve_territory_name(container, req.dataset_id, dpto_gid) if dpto_gid else None
    )

    requested_ids = list(req.metric_ids) or list(_DEFAULT_BRIEF_CENSUS_METRICS)
    census_entries: list[DecisionBriefMetricEntry] = []
    caveats: list[str] = []
    provenances: list[AnalysisProvenance] = []
    skipped_reasons: list[str] = []

    for m_id in requested_ids:
        metric = container.catalog.get_metric(m_id)
        if metric is None:
            continue

        c_avail = metric.datasets.get(req.dataset_id)
        if c_avail is None or not c_avail.disponible or c_avail.definicion is None:
            continue

        try:
            bench = benchmark_territory(
                container,
                TerritoryBenchmarkRequest(
                    dataset_id=req.dataset_id,
                    metric_id=m_id,
                    focus_geo_id=req.focus_geo_id,
                ),
            )
        except GeoQuipuError as exc:
            if exc.detail not in skipped_reasons:
                skipped_reasons.append(exc.detail)
            continue

        delta_pp: float | None = None
        comp_label: str | None = None
        if (
            req.compare_dataset_id
            and req.compare_dataset_id != req.dataset_id
            and parsed.geo_level
            in {GeoLevel.DEPARTAMENTO, GeoLevel.PROVINCIA, GeoLevel.DISTRITO}
        ):
            try:
                cmp_res = compare_intercensal(
                    container,
                    IntercensalQueryRequest(
                        metric_canonical_id=m_id,
                        dataset_a=req.compare_dataset_id,
                        dataset_b=req.dataset_id,
                        geo_level=parsed.geo_level,
                        mode=HarmonizationMode.FRONTERAS_CONSTANTES,
                    ),
                )
                comp_label = cmp_res.comparability.value
                cmp_row = next(
                    (r for r in cmp_res.rows if r.geo_id == req.focus_geo_id), None
                )
                if cmp_row is not None and not cmp_row.suppressed:
                    delta_pp = cmp_row.delta_pp
            except GeoQuipuError:
                delta_pp = None

        nat_ref = next((r for r in bench.references if r.geo_level == "pais"), None)
        census_entries.append(
            DecisionBriefMetricEntry(
                dataset_id=req.dataset_id,
                metric_id=m_id,
                metric_name=metric.nombre_corto,
                unit=metric.unit.value,
                geo_level=bench.resolved_geo_level.value,
                geo_id=bench.focus_geo_id,
                territory_name=bench.focus_nombre,
                display_value=bench.focus_value,
                ci_low=bench.ci_low,
                ci_high=bench.ci_high,
                national_value=nat_ref.display_value if nat_ref else None,
                delta_pp_2017_2025=delta_pp,
                comparability=comp_label,
                plain_explanation=metric.plain_explanation,
                trust=bench.trust,
                citation=bench.provenance.citation,
            )
        )
        provenances.append(bench.provenance)
        for w in bench.trust.plain_warnings:
            if w not in caveats:
                caveats.append(w)

    for reason in skipped_reasons:
        if reason not in caveats:
            caveats.append(reason)

    followups = [
        f"¿Qué distritos de {dpto_name or focus_name} tienen mayor brecha en servicios básicos?",
        f"¿Cómo cambió el acceso a agua y electricidad en {focus_name} entre 2017 y 2025?",
        "Explícame qué significa cada indicador sin términos técnicos",
    ]
    return DecisionBriefResponse(
        focus_geo_id=req.focus_geo_id,
        focus_nombre=focus_name,
        focus_level=parsed.geo_level.value,
        department_geo_id=dpto_gid,
        department_nombre=dpto_name,
        dataset_id=req.dataset_id,
        compare_dataset_id=req.compare_dataset_id,
        census_indicators=census_entries,
        plain_caveats=caveats,
        suggested_followups=followups,
        provenances=provenances,
    )
