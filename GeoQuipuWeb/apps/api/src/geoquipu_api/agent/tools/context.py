"""Contexto compartido por turno y helpers territoriales de QuipuBot [SPEC-03 §5]."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from geoquipu_api.agent.guards import collect_numbers_and_ids
from geoquipu_api.deps import AppContainer
from geoquipu_core import AnalysisProvenance, GeoQuipuError

_DATASET_YEAR_RE = re.compile(r"(\d{4})")


@dataclass
class QuipuBotDeps:
    """Estado por turno compartido entre todas las herramientas y el stream SSE."""

    container: AppContainer
    default_dataset_id: str = "censo_2017"
    ui_actions: list[dict[str, Any]] = field(default_factory=list)
    provenances: list[AnalysisProvenance] = field(default_factory=list)
    collected_numbers: set[float] = field(default_factory=set)
    collected_identifiers: set[str] = field(default_factory=set)
    entity_values: dict[str, set[float]] = field(default_factory=dict)
    summary_numbers: set[float] = field(default_factory=set)
    collected_years: set[float] = field(default_factory=set)
    decision_cards: list[dict[str, Any]] = field(default_factory=list)
    tools_called: list[str] = field(default_factory=list)
    last_resolved_geo_id: str | None = None
    last_resolved_level: str | None = None

    def record_data(self, data: Any) -> None:
        collect_numbers_and_ids(
            data,
            numbers=self.collected_numbers,
            identifiers=self.collected_identifiers,
        )

    def record_summary_data(self, data: Any) -> None:
        collect_numbers_and_ids(
            data,
            numbers=self.summary_numbers,
            identifiers=self.collected_identifiers,
        )

    def record_entity_values(self, entity_name: str | None, data: Any) -> None:
        if not entity_name:
            return
        key = entity_name.strip()
        if not key:
            return
        bucket = self.entity_values.setdefault(key, set())
        collect_numbers_and_ids(
            data,
            numbers=bucket,
            identifiers=self.collected_identifiers,
        )

    def record_dataset_year(self, dataset_id: str | None) -> None:
        if not dataset_id:
            return
        m = _DATASET_YEAR_RE.search(dataset_id)
        if m:
            self.collected_years.add(float(int(m.group(1))))

    def push_decision_card(self, card: dict[str, Any]) -> None:
        self.decision_cards.append(card)

    def push_ui_action(self, action_type: str, payload: dict[str, Any]) -> None:
        self.ui_actions.append({"type": action_type, "payload": payload})


def error_envelope(exc: GeoQuipuError) -> dict[str, Any]:
    """Serializa un error controlado de GeoQuipu para retorno de herramientas LLM."""
    return {
        "blocked": True,
        "code": exc.code.value,
        "detail": exc.detail,
        "extensions": exc.extensions,
    }


def resolve_focus_bbox(
    container: AppContainer,
    dataset_id: str,
    geo_id: str | None,
) -> list[float] | None:
    """Devuelve `[minx, miny, maxx, maxy]` del territorio indicado o `None`."""
    if not geo_id or geo_id == "pais:PER":
        return None
    entry = container.territory_index.get(dataset_id, geo_id)
    if entry and entry.bbox and len(entry.bbox) == 4:
        return list(entry.bbox)
    return None


def inherit_turn_scope(
    deps: QuipuBotDeps,
    *,
    geo_level: str,
    focus_geo_id: str | None,
    parent_geo_id: str | None,
) -> tuple[str | None, str | None]:
    """Hereda el territorio resuelto en el mismo turno si el LLM omite el filtro."""
    if focus_geo_id or parent_geo_id:
        return focus_geo_id, parent_geo_id
    resolved = deps.last_resolved_geo_id
    resolved_lvl = deps.last_resolved_level
    if not resolved or resolved == "pais:PER":
        return None, None
    if resolved_lvl == geo_level:
        return resolved, None
    if resolved_lvl == "departamento" and geo_level in {"provincia", "distrito"}:
        return None, resolved
    if resolved_lvl == "provincia" and geo_level == "distrito":
        return None, resolved
    return resolved, None


def resolve_scope_geometry(
    container: AppContainer,
    *,
    dataset_id: str,
    geo_level: str,
    focus_geo_id: str | None,
    parent_geo_id: str | None,
) -> tuple[list[float] | None, dict[str, Any] | None, dict[str, list[float]]]:
    """Resuelve centro focal, contexto jerárquico y centroides de etiquetas visibles."""
    target_id = (
        focus_geo_id
        if focus_geo_id and focus_geo_id != "pais:PER"
        else (parent_geo_id if parent_geo_id and parent_geo_id != "pais:PER" else None)
    )
    focus_center: list[float] | None = None
    focus_context: dict[str, Any] | None = None
    if target_id:
        entry = container.territory_index.get(dataset_id, target_id)
        if entry is not None:
            if entry.lon is not None and entry.lat is not None:
                focus_center = [round(entry.lon, 5), round(entry.lat, 5)]
            focus_context = {
                "geo_id": entry.geo_id,
                "nombre": entry.nombre,
                "geo_level": entry.geo_level,
                "nombre_prov": entry.nombre_prov,
                "nombre_dpto": entry.nombre_dpto,
            }

    label_points: dict[str, list[float]] = {}
    if focus_geo_id and focus_geo_id != "pais:PER" and not parent_geo_id:
        entry = container.territory_index.get(dataset_id, focus_geo_id)
        if entry is not None and entry.lon is not None and entry.lat is not None:
            label_points[entry.geo_id] = [round(entry.lon, 5), round(entry.lat, 5)]
    elif parent_geo_id and parent_geo_id != "pais:PER":
        direct_children = container.territory_index.children_of(dataset_id, parent_geo_id)
        candidates = []
        for child in direct_children:
            if child.geo_level == geo_level:
                candidates.append(child)
            elif child.geo_level == "provincia" and geo_level == "distrito":
                candidates.extend(container.territory_index.children_of(dataset_id, child.geo_id))
        for item in candidates[:300]:
            if item.lon is not None and item.lat is not None:
                label_points[item.geo_id] = [round(item.lon, 5), round(item.lat, 5)]
    elif geo_level == "departamento" or geo_level == "pais":
        for item in container.territory_index.children_of(dataset_id, "pais:PER"):
            if item.lon is not None and item.lat is not None:
                label_points[item.geo_id] = [round(item.lon, 5), round(item.lat, 5)]

    return focus_center, focus_context, label_points


def build_scope_payload(
    deps: QuipuBotDeps,
    *,
    dataset_id: str,
    geo_level: str,
    focus_geo_id: str | None,
    parent_geo_id: str | None,
) -> dict[str, Any]:
    """Calcula aislamiento territorial, encuadre y centroides para etiquetas en mapa."""
    isolated_geo_id = (
        focus_geo_id
        if focus_geo_id and focus_geo_id != "pais:PER" and not parent_geo_id
        else None
    )
    filter_prefix: str | None = None
    if parent_geo_id and parent_geo_id != "pais:PER" and not isolated_geo_id:
        _, _, parent_code = parent_geo_id.partition(":")
        if parent_code.isdigit():
            child_prefix = "prov" if geo_level == "provincia" else "dist"
            filter_prefix = f"{child_prefix}:{parent_code}"
    bbox_target = isolated_geo_id or (
        parent_geo_id if parent_geo_id and parent_geo_id != "pais:PER" else None
    )
    focus_center, focus_context, label_points = resolve_scope_geometry(
        deps.container,
        dataset_id=dataset_id,
        geo_level=geo_level,
        focus_geo_id=focus_geo_id,
        parent_geo_id=parent_geo_id,
    )
    return {
        "isolated_geo_id": isolated_geo_id,
        "filter_prefix": filter_prefix,
        "focus_bbox": resolve_focus_bbox(deps.container, dataset_id, bbox_target),
        "focus_center": focus_center,
        "focus_context": focus_context,
        "label_points": label_points,
    }


def build_chart_row_meta(
    focus_entry: Any,
    row_geo_id: Any,
    default_level: str,
) -> dict[str, Any]:
    """Adjunta contexto territorial (`provincia`, `departamento`, nivel) al gráfico."""
    if focus_entry is not None and row_geo_id == focus_entry.geo_id:
        return {
            "geo_level": focus_entry.geo_level,
            "nombre_prov": focus_entry.nombre_prov,
            "nombre_dpto": focus_entry.nombre_dpto,
        }
    return {
        "geo_level": default_level,
        "nombre_prov": None,
        "nombre_dpto": None,
    }


def select_focused_and_ranked_rows(
    rows: list[dict[str, Any]],
    *,
    value_key: str,
    focus_geo_id: str | None,
    sort_by: str,
    top_n: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Extrae filas enfocadas, muestra ordenada y extremos superior/inferior no suprimidos."""
    capped_n = max(1, min(30, top_n))
    focused = (
        [r for r in rows if r.get("geo_id") == focus_geo_id]
        if focus_geo_id
        else []
    )
    valid = [
        r
        for r in rows
        if not r.get("suppressed") and isinstance(r.get(value_key), int | float)
    ]
    desc_sorted = sorted(valid, key=lambda r: float(r[value_key]), reverse=True)
    asc_sorted = list(reversed(desc_sorted))

    if sort_by in {"highest", "highest_delta"}:
        sample = desc_sorted[:capped_n]
    elif sort_by in {"lowest", "lowest_delta"}:
        sample = asc_sorted[:capped_n]
    else:
        sample = rows[:capped_n]

    return focused, sample, desc_sorted[:5], asc_sorted[:5]
