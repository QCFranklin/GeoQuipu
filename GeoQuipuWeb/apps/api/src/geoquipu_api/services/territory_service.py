"""Servicio de búsqueda, desambiguación y ficha territorial [ARCH-04 §5, SPEC-03 §2]."""

from __future__ import annotations

import time
from typing import Any

import polars as pl

from geoquipu_api.deps import AppContainer, TerritoryEntry, TerritoryMatch, normalize_search_text
from geoquipu_api.services.contracts import (
    TerritoryOfficialCounts,
    TerritoryProfile,
    TerritoryResolveResponse,
)
from geoquipu_core import (
    AnalysisPreconditionFailedError,
    AnalysisProvenance,
    DatasetNotFoundError,
    GeoLevel,
    TerritoryAmbiguousError,
)

_AMBIGUITY_SCORE_GAP = 15.0


def _prefix_for_code(code: str) -> str | None:
    if len(code) == 6:
        return f"dist:{code}"
    if len(code) == 4:
        return f"prov:{code}"
    if len(code) == 2:
        return f"dpto:{code}"
    return None


def _resolve_lima_structural_alias(
    container: AppContainer,
    *,
    geo_id: str,
    dataset_id: str,
) -> str | None:
    """Resuelve equivalencias entre `Lima (15)` en 2017 y `26`/`27` en 2025."""
    prefix, _, code = geo_id.partition(":")
    if not code:
        return None
    if prefix == "dpto":
        if code == "15" and dataset_id == "censo_2025":
            for cand in ("dpto:27", "dpto:26"):
                if container.territory_index.get(dataset_id, cand) is not None:
                    return cand
        if (
            code in {"26", "27"}
            and dataset_id == "censo_2017"
            and container.territory_index.get(dataset_id, "dpto:15") is not None
        ):
            return "dpto:15"
    if prefix == "prov":
        if code == "1501" and dataset_id == "censo_2025":
            return "prov:2701"
        if code.startswith("15") and len(code) == 4 and dataset_id == "censo_2025":
            return f"prov:26{code[2:]}"
        if code == "2701" and dataset_id == "censo_2017":
            return "prov:1501"
        if code.startswith("26") and len(code) == 4 and dataset_id == "censo_2017":
            return f"prov:15{code[2:]}"
    return None


def _resolve_territory_entry(
    container: AppContainer,
    *,
    dataset_id: str,
    geo_id: str,
) -> TerritoryEntry | None:
    """Resuelve territorio por ID exacto o crosswalk (`15`/`26`/`27`, `harm:`)."""
    direct = container.territory_index.get(dataset_id, geo_id)
    if direct is not None:
        return direct

    candidates: list[str] = []
    if geo_id.startswith("harm:"):
        code = geo_id.rsplit(":", maxsplit=1)[-1]
        direct_harm_code = _prefix_for_code(code)
        if direct_harm_code:
            candidates.append(direct_harm_code)

    cw = container.load_crosswalk()
    if cw is not None and cw.height > 0:
        if geo_id.startswith("harm:"):
            sub = cw.filter(pl.col("harmonized_geo_id") == geo_id)
            if sub.height > 0:
                sub = sub.sort("peso_poblacional", descending=True)
                cols = (
                    ("target_geo_id", "source_geo_id")
                    if "2025" in dataset_id
                    else ("source_geo_id", "target_geo_id")
                )
                for col in cols:
                    candidates.extend(str(v) for v in sub[col].to_list() if v)
        else:
            from_src = cw.filter(
                (pl.col("source_geo_id") == geo_id) & (pl.col("target_dataset_id") == dataset_id)
            )
            if from_src.height > 0:
                from_src = from_src.sort("peso_poblacional", descending=True)
                candidates.extend(str(v) for v in from_src["target_geo_id"].to_list() if v)
            from_tgt = cw.filter(
                (pl.col("target_geo_id") == geo_id) & (pl.col("source_dataset_id") == dataset_id)
            )
            if from_tgt.height > 0:
                from_tgt = from_tgt.sort("peso_poblacional", descending=True)
                candidates.extend(str(v) for v in from_tgt["source_geo_id"].to_list() if v)

    alias = _resolve_lima_structural_alias(container, geo_id=geo_id, dataset_id=dataset_id)
    if alias:
        candidates.insert(0, alias)
    for cand in list(candidates):
        cand_alias = _resolve_lima_structural_alias(container, geo_id=cand, dataset_id=dataset_id)
        if cand_alias:
            candidates.append(cand_alias)

    for cand in candidates:
        resolved = container.territory_index.get(dataset_id, cand)
        if resolved is not None:
            return resolved
    return None


def _ensure_dataset_exists(container: AppContainer, dataset_id: str) -> None:
    if (
        dataset_id not in container.catalog.censuses
        and dataset_id not in container.territory_index.datasets()
    ):
        raise DatasetNotFoundError(f"Operativo no encontrado: `{dataset_id}`.")


def _is_ambiguous_match_list(candidates: list[TerritoryMatch], raw_query: str) -> bool:
    if len(candidates) <= 1:
        return False
    first, second = candidates[0], candidates[1]
    if raw_query.strip() == first.geo_id or raw_query.strip() == first.codigo:
        return False
    if normalize_search_text(first.nombre) == normalize_search_text(second.nombre):
        return True
    return (first.score - second.score) < _AMBIGUITY_SCORE_GAP


def _effective_territory_dataset(container: AppContainer, dataset_id: str) -> str:
    """Resuelve el diccionario territorial de referencia (las encuestas heredan `censo_2017`)."""
    if dataset_id in container.territory_index.datasets():
        return dataset_id
    ds = container.catalog.get_census(dataset_id)
    if ds is not None and ds.dataset_kind == "encuesta":
        for fallback in ("censo_2017", "censo_2025"):
            if fallback in container.territory_index.datasets():
                return fallback
    return dataset_id


def resolve_territory(
    container: AppContainer,
    *,
    query: str,
    dataset_id: str = "censo_2017",
    geo_level: GeoLevel | str | None = None,
    limit: int = 10,
    raise_on_ambiguous: bool = False,
) -> TerritoryResolveResponse:
    """Resuelve consultas textuales o UBIGEO contra `diccionario_geografico` en memoria."""
    _ensure_dataset_exists(container, dataset_id)
    index_dataset = _effective_territory_dataset(container, dataset_id)
    level_str = geo_level.value if isinstance(geo_level, GeoLevel) else geo_level

    candidates = container.territory_index.search(
        query,
        dataset_id=index_dataset,
        geo_level=level_str,
        limit=limit,
    )
    ambiguous = _is_ambiguous_match_list(candidates, query)

    if ambiguous and raise_on_ambiguous:
        raise TerritoryAmbiguousError(
            f"La consulta '{query}' coincide con múltiples territorios en `{dataset_id}`; "
            "especifique departamento o provincia.",
            extensions={
                "query": query,
                "dataset_id": dataset_id,
                "candidates": [c.model_dump(mode="json") for c in candidates],
            },
        )

    selected = (
        candidates[0].geo_id
        if (len(candidates) == 1 or (candidates and not ambiguous))
        else None
    )
    return TerritoryResolveResponse(
        query=query,
        dataset_id=dataset_id,
        geo_level=level_str,
        ambiguous=ambiguous,
        selected_geo_id=selected,
        candidates=candidates,
    )


def _fetch_official_counts(
    container: AppContainer,
    *,
    dataset_id: str,
    geo_id: str,
    geo_level: str,
) -> TerritoryOfficialCounts:
    if container.clickhouse_client is not None:
        try:
            res = container.clickhouse_client.query(
                "SELECT pob_censada, hogares, viviendas_empadronadas, source_mode "
                "FROM agregados_territoriales "
                "WHERE dataset_id = {dataset_id:String} AND geo_id = {geo_id:String} "
                "LIMIT 1",
                parameters={"dataset_id": dataset_id, "geo_id": geo_id},
            )
            if res.result_rows:
                row = res.result_rows[0]
                return TerritoryOfficialCounts(
                    pob_censada=int(row[0]) if row[0] is not None else None,
                    hogares=int(row[1]) if row[1] is not None else None,
                    viviendas_empadronadas=int(row[2]) if row[2] is not None else None,
                    source_mode=str(row[3]) if row[3] is not None else None,
                )
        except Exception:
            pass

    agg_path = container.release_dir / dataset_id / "agg" / f"agregados_{geo_level}.parquet"
    if agg_path.is_file():
        df = pl.read_parquet(agg_path).filter(pl.col("geo_id") == geo_id)
        if df.height > 0:
            rec: dict[str, Any] = df.row(0, named=True)
            return TerritoryOfficialCounts(
                pob_censada=int(rec["pob_censada"]) if rec.get("pob_censada") is not None else None,
                hogares=int(rec["hogares"]) if rec.get("hogares") is not None else None,
                viviendas_empadronadas=(
                    int(rec["viviendas_empadronadas"])
                    if rec.get("viviendas_empadronadas") is not None
                    else None
                ),
                source_mode=str(rec["source_mode"]) if rec.get("source_mode") else None,
            )
    return TerritoryOfficialCounts()


def try_get_cached_territory_profile(
    container: AppContainer,
    *,
    geo_id: str,
    dataset_id: str = "censo_2017",
) -> TerritoryProfile | None:
    """Devuelve ficha territorial desde caché L1 si ya fue materializada."""
    _ensure_dataset_exists(container, dataset_id)
    hot_key = (
        f"profile:{id(container.clickhouse_client)}:"
        f"{container.settings.geoquipu_data_release}:{dataset_id}:{geo_id}"
    )
    cached_profile = container.hot_cache.get(hot_key)
    return cached_profile if isinstance(cached_profile, TerritoryProfile) else None


def get_territory_profile(
    container: AppContainer,
    *,
    geo_id: str,
    dataset_id: str = "censo_2017",
) -> TerritoryProfile:
    """Devuelve la ficha territorial completa con jerarquía y cifras oficiales INEI."""
    t0 = time.perf_counter()
    _ensure_dataset_exists(container, dataset_id)
    index_dataset = _effective_territory_dataset(container, dataset_id)

    entry = _resolve_territory_entry(container, dataset_id=index_dataset, geo_id=geo_id)
    if entry is None:
        raise AnalysisPreconditionFailedError(
            f"Territorio `{geo_id}` no encontrado en el operativo `{dataset_id}`."
        )

    canonical_geo_id = entry.geo_id
    hot_key = (
        f"profile:{id(container.clickhouse_client)}:"
        f"{container.settings.geoquipu_data_release}:{dataset_id}:{geo_id}"
    )
    cached_profile = container.hot_cache.get(hot_key)
    if isinstance(cached_profile, TerritoryProfile):
        return cached_profile

    ancestors = container.territory_index.ancestors_of(index_dataset, canonical_geo_id)
    children = sorted(
        container.territory_index.children_of(index_dataset, canonical_geo_id),
        key=lambda c: c.geo_id,
    )
    counts = _fetch_official_counts(
        container,
        dataset_id=index_dataset,
        geo_id=canonical_geo_id,
        geo_level=entry.geo_level,
    )
    census = container.catalog.get_census(dataset_id)
    elapsed_ms = int((time.perf_counter() - t0) * 1000)

    provenance = AnalysisProvenance(
        release_id=container.settings.geoquipu_data_release,
        catalog_version=container.catalog.catalog_version,
        dataset_id=dataset_id,
        metric_id="conteos_oficiales_territorio",
        metric_version=1,
        geo_level=entry.geo_level,
        territory_scope=canonical_geo_id,
        source_table="agregados_territoriales",
        n_units=1,
        n_units_suppressed=0,
        n_observations_valid=counts.pob_censada or 0,
        n_excluded_or_missing=0,
        statistical_methods=["conteo_oficial_inei"],
        warnings=(
            [f"Equivalencia UBIGEO aplicada ({geo_id} → {canonical_geo_id})."]
            if canonical_geo_id != geo_id
            else []
        ),
        citation=census.citacion if census else "INEI — Censos Nacionales",
        execution_ms=max(0, elapsed_ms),
    )

    profile = TerritoryProfile(
        dataset_id=dataset_id,
        territory=entry,
        ancestors=ancestors,
        children_count=len(children),
        children_sample=children[:250],
        official_counts=counts,
        provenance=provenance,
    )
    container.hot_cache.set(
        hot_key,
        profile,
        ttl_seconds=container.api_settings.api_cache_ttl_seconds,
    )
    return profile
