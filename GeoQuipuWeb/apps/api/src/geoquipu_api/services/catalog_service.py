"""Servicios del catálogo semántico y notas metodológicas [SPEC-03 §1, §5]."""

from __future__ import annotations

from rapidfuzz import fuzz

from geoquipu_api.deps import AppContainer, normalize_search_text
from geoquipu_api.services.contracts import (
    DatasetInfo,
    MethodologyNoteResponse,
    MetricDatasetDetail,
    MetricDetail,
    MetricSummaryItem,
)
from geoquipu_core import ComparabilityLevel, MetricNotFoundError
from geoquipu_semantic import MetricSpec


def _find_crosswalk_entry(
    container: AppContainer,
    metric_id: str,
    crosswalk_id: str = "2017_2025",
):
    cw = container.catalog.metric_crosswalks.get(crosswalk_id)
    if cw is None:
        return None
    for entry in cw.entries:
        if entry.metric_id == metric_id:
            return entry
    return None


def _to_metric_summary(
    container: AppContainer,
    metric: MetricSpec,
    *,
    comparable_con: str | None = None,
    score: float | None = None,
) -> MetricSummaryItem:
    cw_entry = _find_crosswalk_entry(container, metric.metric_id)
    datasets_avail = [ds for ds, info in metric.datasets.items() if info.disponible]
    return MetricSummaryItem(
        metric_id=metric.metric_id,
        version=metric.version,
        nombre=metric.nombre,
        nombre_corto=metric.nombre_corto,
        descripcion=metric.descripcion,
        domain=metric.domain.value,
        entity=metric.entity.value,
        type=metric.type.value,
        unit=metric.unit.value,
        display_multiplier=metric.display_multiplier,
        polarity=metric.polarity.value,
        datasets_disponibles=datasets_avail,
        sinonimos=list(metric.sinonimos),
        plain_explanation=metric.plain_explanation,
        comparabilidad=cw_entry.comparability if cw_entry else None,
        crosswalk_motivo=cw_entry.motivo if cw_entry else None,
        score=score,
    )


def list_datasets(container: AppContainer) -> list[DatasetInfo]:
    """Lista los operativos censales y encuestas registrados en el catálogo."""
    items: list[DatasetInfo] = []
    for ds in container.catalog.censuses.values():
        items.append(
            DatasetInfo(
                dataset_id=ds.dataset_id,
                version=ds.version,
                nombre=ds.nombre,
                nombre_corto=ds.nombre_corto,
                fecha_referencia=ds.fecha_referencia.isoformat(),
                anio=ds.anio,
                operativo=ds.operativo,
                dataset_kind=ds.dataset_kind,
                fuente_institucion=ds.fuente_institucion,
                universo=ds.universo,
                microdata_status=ds.microdata_status,
                niveles_geograficos=list(ds.niveles_geograficos),
                citacion=ds.citacion,
            )
        )
    return sorted(items, key=lambda x: x.anio)


def list_metrics(
    container: AppContainer,
    *,
    dataset_id: str | None = None,
    dominio: str | None = None,
    comparable_con: str | None = None,
) -> list[MetricSummaryItem]:
    """Lista métricas filtrables por operativo, dominio o comparabilidad intercensal."""
    results: list[MetricSummaryItem] = []
    for metric in container.catalog.metrics.values():
        if dominio and metric.domain.value != dominio:
            continue
        if dataset_id:
            avail = metric.datasets.get(dataset_id)
            if avail is None or not avail.disponible:
                continue
        if comparable_con:
            avail_target = metric.datasets.get(comparable_con)
            if avail_target is None or not avail_target.disponible:
                continue
            cw_entry = _find_crosswalk_entry(container, metric.metric_id)
            if cw_entry is not None and cw_entry.comparability == ComparabilityLevel.NO_COMPARABLE:
                continue
        results.append(_to_metric_summary(container, metric, comparable_con=comparable_con))
    return sorted(results, key=lambda m: (m.domain, m.metric_id))


def search_semantic_catalog(
    container: AppContainer,
    *,
    query: str,
    dataset_id: str | None = None,
    dominio: str | None = None,
    limit: int = 8,
) -> list[MetricSummaryItem]:
    """Busca métricas en nombres, IDs, dominios y descripciones usando fuzzy matching."""
    norm_q = normalize_search_text(query)
    if not norm_q:
        return list_metrics(container, dataset_id=dataset_id, dominio=dominio)[:limit]

    tokens = norm_q.split()
    scored: list[MetricSummaryItem] = []

    for metric in container.catalog.metrics.values():
        if dominio and metric.domain.value != dominio:
            continue
        if dataset_id:
            avail = metric.datasets.get(dataset_id)
            if avail is None or not avail.disponible:
                continue

        synonyms_text = normalize_search_text(" ".join(metric.sinonimos))
        plain_text = normalize_search_text(
            " ".join(
                [
                    metric.plain_explanation or "",
                    *metric.decision_use_cases,
                ]
            )
        )
        searchable = normalize_search_text(
            " ".join(
                [
                    metric.metric_id.replace("_", " "),
                    metric.nombre,
                    metric.nombre_corto,
                    metric.domain.value,
                    metric.descripcion,
                    synonyms_text,
                    plain_text,
                    *(
                        avail.universo_descripcion or ""
                        for avail in metric.datasets.values()
                        if avail.disponible
                    ),
                ]
            )
        )
        title_text = normalize_search_text(
            f"{metric.metric_id.replace('_', ' ')} {metric.nombre} {metric.nombre_corto}"
        )
        norm_synonyms = [normalize_search_text(s) for s in metric.sinonimos if s.strip()]

        token_hits = sum(1 for tok in tokens if tok in searchable)
        synonym_token_hits = sum(
            1 for tok in tokens if any(tok in syn.split() or tok == syn for syn in norm_synonyms)
        )
        base_score = float(fuzz.token_set_ratio(norm_q, title_text))
        syn_score = (
            max((float(fuzz.token_set_ratio(norm_q, syn)) for syn in norm_synonyms), default=0.0)
            * 0.98
        )
        desc_score = float(fuzz.token_set_ratio(norm_q, searchable)) * 0.90
        score = max(base_score, syn_score, desc_score) + token_hits * 6.0 + synonym_token_hits * 8.0
        if norm_q in title_text or any(norm_q == syn or norm_q in syn for syn in norm_synonyms):
            score += 12.0
        score = min(100.0, round(score, 2))

        if score >= 58.0 or token_hits > 0:
            scored.append(_to_metric_summary(container, metric, score=score))

    scored.sort(key=lambda m: (-(m.score or 0.0), m.metric_id))
    return scored[:limit]


def get_metric_detail(container: AppContainer, metric_id: str) -> MetricDetail:
    """Devuelve la ficha metodológica completa de una métrica."""
    metric = container.catalog.get_metric(metric_id)
    if metric is None:
        raise MetricNotFoundError(f"Métrica no encontrada en el catálogo: `{metric_id}`.")

    notes_md = {
        nid: container.catalog.notes[nid]
        for nid in metric.nota_ids
        if nid in container.catalog.notes
    }
    ds_details: list[MetricDatasetDetail] = []
    for ds_id, avail in metric.datasets.items():
        defn = avail.definicion
        defn_s = avail.definicion_encuesta
        vars_req = (
            list(defn.vars_required)
            if defn
            else (list(defn_s.vars_required) if defn_s else [])
        )
        ds_details.append(
            MetricDatasetDetail(
                dataset_id=ds_id,
                disponible=avail.disponible,
                universo_descripcion=avail.universo_descripcion,
                motivo_no_disponible=avail.motivo_no_disponible,
                niveles_habilitados=list(avail.niveles_habilitados)
                if avail.niveles_habilitados
                else None,
                vars_required=vars_req,
                universe_sql=defn.universe if defn else (defn_s.universe if defn_s else None),
                numerator_sql=defn.numerator if defn else (defn_s.value_expr if defn_s else None),
                denominator_sql=(
                    defn.denominator if defn else (defn_s.denominator_expr if defn_s else None)
                ),
            )
        )

    cw_entry = _find_crosswalk_entry(container, metric.metric_id)
    return MetricDetail(
        metric_id=metric.metric_id,
        version=metric.version,
        nombre=metric.nombre,
        nombre_corto=metric.nombre_corto,
        descripcion=metric.descripcion,
        domain=metric.domain.value,
        entity=metric.entity.value,
        type=metric.type.value,
        unit=metric.unit.value,
        display_multiplier=metric.display_multiplier,
        polarity=metric.polarity.value,
        nota_ids=list(metric.nota_ids),
        notas_markdown=notes_md,
        sinonimos=list(metric.sinonimos),
        plain_explanation=metric.plain_explanation,
        decision_use_cases=list(metric.decision_use_cases),
        interpretation_warnings=list(metric.interpretation_warnings),
        datasets=ds_details,
        comparabilidad=cw_entry.comparability if cw_entry else None,
        crosswalk_motivo=cw_entry.motivo if cw_entry else None,
        advertencia_comparabilidad=cw_entry.advertencia_usuario if cw_entry else None,
    )


def get_methodology_note(
    container: AppContainer,
    *,
    metric_id: str | None = None,
    nota_id: str | None = None,
) -> MethodologyNoteResponse:
    """Recupera notas metodológicas por `metric_id`, `nota_id` o ambas."""
    sections: list[str] = []
    resolved_note_ids: list[str] = []
    comparability: ComparabilityLevel | None = None

    if metric_id:
        detail = get_metric_detail(container, metric_id)
        comparability = detail.comparabilidad
        sections.append(f"## {detail.nombre} (`{detail.metric_id}`)\n\n{detail.descripcion}")
        if detail.plain_explanation:
            sections.append(f"**En palabras simples:** {detail.plain_explanation}")
        if detail.interpretation_warnings:
            warnings_txt = "\n".join(f"- {w}" for w in detail.interpretation_warnings)
            sections.append(f"**Cautelas de lectura:**\n{warnings_txt}")
        for ds in detail.datasets:
            estado = "Disponible" if ds.disponible else f"No disponible ({ds.motivo_no_disponible})"
            line = f"- **{ds.dataset_id}**: {estado}."
            if ds.universo_descripcion:
                line += f" Universo: {ds.universo_descripcion}"
            sections.append(line)
        if detail.comparabilidad:
            comp_txt = (
                f"- **Comparabilidad 2017 ↔ 2025**: `{detail.comparabilidad.value}`. "
                f"{detail.crosswalk_motivo or ''}"
            )
            if detail.advertencia_comparabilidad:
                comp_txt += f" ({detail.advertencia_comparabilidad})"
            sections.append(comp_txt)
        for nid, md in detail.notas_markdown.items():
            resolved_note_ids.append(nid)
            sections.append(f"### Nota `{nid}`\n\n{md}")

    if nota_id:
        if nota_id not in container.catalog.notes:
            raise MetricNotFoundError(f"Nota metodológica no encontrada: `{nota_id}`.")
        if nota_id not in resolved_note_ids:
            resolved_note_ids.append(nota_id)
            sections.append(f"### Nota `{nota_id}`\n\n{container.catalog.notes[nota_id]}")

    if not sections:
        # Sin filtros: devuelve índice breve de notas metodológicas disponibles
        for nid, md in sorted(container.catalog.notes.items()):
            resolved_note_ids.append(nid)
            sections.append(f"### Nota `{nid}`\n\n{md}")

    return MethodologyNoteResponse(
        metric_id=metric_id,
        nota_id=nota_id,
        markdown="\n\n".join(sections),
        nota_ids=resolved_note_ids,
        comparability=comparability,
    )
