"""Constructor y verificador de tablas `ubigeo_crosswalk` con conservación de masa [SPEC-02]."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import cast

import polars as pl

from geoquipu_harmonization.models import CROSSWALK_POLARS_SCHEMA, CrosswalkTypeChange


def _as_float(value: object) -> float:
    if value is None:
        return 0.0
    return float(cast(float | int | str, value))


def normalize_lima_ubigeo(ubigeo: str) -> str:
    """Recodifica códigos INEI 2025 de Lima (`26xxxx` / `27xxxx`) al estándar `15xxxx`."""
    clean = ubigeo.strip()
    if len(clean) == 6 and clean[:2] in {"26", "27"}:
        return f"15{clean[2:]}"
    return clean


@dataclass(slots=True)
class _EdgeData:
    source_geo_id: str
    target_geo_id: str
    area_interseccion: float
    peso_area_raw: float
    norma_legal: str | None
    from_norm: bool
    from_spatial: bool
    from_recodification: bool


class _UnionFind:
    def __init__(self) -> None:
        self._parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        root = self._parent.setdefault(x, x)
        while root != self._parent[root]:
            root = self._parent[root]
        while x != root:
            nxt = self._parent[x]
            self._parent[x] = root
            x = nxt
        return root

    def union(self, a: str, b: str) -> None:
        ra = self.find(a)
        rb = self.find(b)
        if ra != rb:
            self._parent[rb] = ra


def _normalize_weights_exact(values: list[float]) -> list[float]:
    total = sum(values)
    if total <= 0.0:
        n = len(values)
        norm = [1.0 / n for _ in range(n)]
    else:
        norm = [v / total for v in values]
    max_idx = max(range(len(norm)), key=lambda idx: norm[idx])
    norm[max_idx] += 1.0 - sum(norm)
    return norm


def build_crosswalk_table(
    *,
    crosswalk_id: str,
    from_dataset_id: str,
    to_dataset_id: str,
    source_units: pl.DataFrame,
    target_units: pl.DataFrame,
    spatial_overlaps: pl.DataFrame,
    normative_splits: pl.DataFrame | None = None,
    overlap_threshold: float = 0.01,
) -> pl.DataFrame:
    """Construye `ubigeo_crosswalk` con componentes conexas y pesos conservativos."""
    src_by_gid: dict[str, dict[str, object]] = {}
    src_by_norm: dict[str, str] = {}
    for row in source_units.to_dicts():
        gid = str(row["geo_id"])
        code = str(row["codigo"])
        src_by_gid[gid] = row
        src_by_norm[normalize_lima_ubigeo(code)] = gid

    tgt_by_gid: dict[str, dict[str, object]] = {}
    tgt_by_norm: dict[str, list[str]] = defaultdict(list)
    for row in target_units.to_dicts():
        gid = str(row["geo_id"])
        code = str(row["codigo"])
        tgt_by_gid[gid] = row
        tgt_by_norm[normalize_lima_ubigeo(code)].append(gid)

    edges: dict[tuple[str, str], _EdgeData] = {}

    def _upsert_edge(
        s_gid: str,
        t_gid: str,
        *,
        area_ov: float = 0.0,
        peso_area_src: float = 0.0,
        norma_legal: str | None = None,
        from_norm: bool = False,
        from_spatial: bool = False,
        from_recod: bool = False,
    ) -> None:
        key = (s_gid, t_gid)
        cur = edges.get(key)
        if cur is None:
            edges[key] = _EdgeData(
                source_geo_id=s_gid,
                target_geo_id=t_gid,
                area_interseccion=area_ov,
                peso_area_raw=peso_area_src,
                norma_legal=norma_legal,
                from_norm=from_norm,
                from_spatial=from_spatial,
                from_recodification=from_recod,
            )
            return
        cur.area_interseccion = max(cur.area_interseccion, area_ov)
        cur.peso_area_raw = max(cur.peso_area_raw, peso_area_src)
        if norma_legal and not cur.norma_legal:
            cur.norma_legal = norma_legal
        cur.from_norm = cur.from_norm or from_norm
        cur.from_spatial = cur.from_spatial or from_spatial
        cur.from_recodification = cur.from_recodification or from_recod

    # 1. Emparejamiento exacto por código normalizado (incluye recodificación Lima 26/27 <-> 15)
    for norm_code, s_gid in src_by_norm.items():
        s_code = str(src_by_gid[s_gid]["codigo"])
        for t_gid in tgt_by_norm.get(norm_code, []):
            t_code = str(tgt_by_gid[t_gid]["codigo"])
            is_lima_recod = s_code != t_code
            _upsert_edge(
                s_gid,
                t_gid,
                norma_legal="INEI-Censo2025-CCDD-Lima" if is_lima_recod else None,
                from_recod=is_lima_recod,
            )

    # 2. Emparejamiento por traslape espacial >= overlap_threshold (1 %)
    for row in spatial_overlaps.to_dicts():
        s_gid = str(row["source_geo_id"])
        t_gid = str(row["target_geo_id"])
        if s_gid not in src_by_gid or t_gid not in tgt_by_gid:
            continue
        peso_src = float(row.get("peso_area_source") or 0.0)
        area_ov = float(row.get("area_interseccion") or 0.0)
        if peso_src >= overlap_threshold:
            _upsert_edge(
                s_gid,
                t_gid,
                area_ov=area_ov,
                peso_area_src=peso_src,
                from_spatial=True,
            )

    # 3. Emparejamiento normativo oficial (escisiones y polígonos ausentes en GPKG)
    if normative_splits is not None and normative_splits.height > 0:
        for row in normative_splits.to_dicts():
            u_nuevo = normalize_lima_ubigeo(str(row["ubigeo_nuevo"]).zfill(6))
            u_madre = normalize_lima_ubigeo(str(row["ubigeo_madre"]).zfill(6))
            s_gid = src_by_norm.get(u_madre)
            t_gids = tgt_by_norm.get(u_nuevo, [])
            if s_gid is None or not t_gids:
                continue
            norma = str(row["norma_legal"]) if row.get("norma_legal") else None
            for t_gid in t_gids:
                _upsert_edge(
                    s_gid,
                    t_gid,
                    norma_legal=norma,
                    from_norm=True,
                )

    unmatched_src = sorted(set(src_by_gid) - {k[0] for k in edges})
    if unmatched_src:
        raise ValueError(
            f"Unidades origen sin correspondencia en `{crosswalk_id}`: {unmatched_src[:10]}"
        )
    unmatched_tgt = sorted(set(tgt_by_gid) - {k[1] for k in edges})
    if unmatched_tgt:
        raise ValueError(
            f"Unidades destino sin correspondencia en `{crosswalk_id}`: {unmatched_tgt[:10]}"
        )

    # 4. Componentes conexas en grafo bipartito (fronteras constantes)
    uf = _UnionFind()
    for s_gid, t_gid in edges:
        uf.union(f"S:{s_gid}", f"T:{t_gid}")

    comp_sources: dict[str, list[str]] = defaultdict(list)
    comp_targets: dict[str, list[str]] = defaultdict(list)
    for s_gid in src_by_gid:
        comp_sources[uf.find(f"S:{s_gid}")].append(s_gid)
    for t_gid in tgt_by_gid:
        comp_targets[uf.find(f"T:{t_gid}")].append(t_gid)

    comp_harm_id: dict[str, str] = {}
    for root, s_list in comp_sources.items():
        canon_code = min(normalize_lima_ubigeo(str(src_by_gid[s]["codigo"])) for s in s_list)
        comp_harm_id[root] = f"harm:{crosswalk_id}:{canon_code}"

    # 5. Pesos conservativos normalizados por source_geo_id y clasificación `tipo_cambio`
    outgoing: dict[str, list[_EdgeData]] = defaultdict(list)
    cluster_norms: dict[str, set[str]] = defaultdict(set)
    cluster_has_norm: dict[str, bool] = defaultdict(bool)
    for edge in edges.values():
        outgoing[edge.source_geo_id].append(edge)
        c_root = uf.find(f"S:{edge.source_geo_id}")
        if edge.from_norm:
            cluster_has_norm[c_root] = True
            if edge.norma_legal:
                cluster_norms[c_root].add(edge.norma_legal)

    records: list[dict[str, object]] = []
    for s_gid in sorted(outgoing):
        e_list = sorted(outgoing[s_gid], key=lambda e: e.target_geo_id)
        root = uf.find(f"S:{s_gid}")
        harm_id = comp_harm_id[root]
        n_s = len(comp_sources[root])
        n_t = len(comp_targets[root])

        raw_area_weights = [
            e.area_interseccion if e.area_interseccion > 0.0 else 0.0 for e in e_list
        ]
        if sum(raw_area_weights) <= 0.0:
            raw_area_weights = [
                _as_float(tgt_by_gid[e.target_geo_id].get("area_km2")) for e in e_list
            ]
        peso_areas = _normalize_weights_exact(raw_area_weights)

        raw_pop_weights = [
            _as_float(tgt_by_gid[e.target_geo_id].get("poblacion_referencia"))
            for e in e_list
        ]
        if sum(raw_pop_weights) > 0.0:
            peso_pops = _normalize_weights_exact(raw_pop_weights)
        else:
            peso_pops = list(peso_areas)

        fallback_norm = "; ".join(sorted(cluster_norms[root])) if cluster_norms[root] else None
        for idx, edge in enumerate(e_list):
            norma_final = edge.norma_legal
            if n_s == 1 and n_t == 1:
                if edge.from_recodification:
                    tipo_cambio = CrosswalkTypeChange.RECODIFICACION
                    revisado_por = "normativa_inei"
                elif edge.from_spatial and (
                    normalize_lima_ubigeo(str(src_by_gid[s_gid]["codigo"]))
                    != normalize_lima_ubigeo(str(tgt_by_gid[edge.target_geo_id]["codigo"]))
                ):
                    tipo_cambio = CrosswalkTypeChange.LIMITE_AJUSTADO
                    revisado_por = "pendiente_revision"
                else:
                    tipo_cambio = CrosswalkTypeChange.SIN_CAMBIO
                    revisado_por = "automatico"
            else:
                if n_t > n_s:
                    tipo_cambio = CrosswalkTypeChange.ESCISION
                elif n_s > n_t and n_t == 1:
                    tipo_cambio = CrosswalkTypeChange.FUSION
                else:
                    tipo_cambio = CrosswalkTypeChange.LIMITE_AJUSTADO
                if edge.from_norm or edge.norma_legal or cluster_has_norm[root]:
                    revisado_por = "normativa_inei"
                    norma_final = edge.norma_legal or fallback_norm
                else:
                    revisado_por = "pendiente_revision"

            records.append(
                {
                    "crosswalk_id": crosswalk_id,
                    "source_dataset_id": from_dataset_id,
                    "source_geo_id": edge.source_geo_id,
                    "target_dataset_id": to_dataset_id,
                    "target_geo_id": edge.target_geo_id,
                    "harmonized_geo_id": harm_id,
                    "peso_area": float(peso_areas[idx]),
                    "peso_poblacional": float(peso_pops[idx]),
                    "tipo_cambio": tipo_cambio.value,
                    "norma_legal": norma_final,
                    "revisado_por": revisado_por,
                }
            )

    df_out = pl.DataFrame(records, schema=CROSSWALK_POLARS_SCHEMA)
    validate_crosswalk_invariants(df_out)
    return df_out


def validate_crosswalk_invariants(df: pl.DataFrame, *, tol: float = 1e-9) -> None:
    """Verifica `D-06`: Σ pesos por `source_geo_id` = 1 ± tol y sin duplicados."""
    if df.height == 0:
        raise ValueError("El crosswalk no puede estar vacío.")

    dups = df.group_by(["source_dataset_id", "source_geo_id", "target_geo_id"]).len().filter(
        pl.col("len") > 1
    )
    if dups.height > 0:
        raise ValueError(f"Pares duplicados en ubigeo_crosswalk: {dups.height}")

    sums = df.group_by(["source_dataset_id", "source_geo_id"]).agg(
        pl.col("peso_area").sum().alias("sum_area"),
        pl.col("peso_poblacional").sum().alias("sum_pop"),
    )
    bad = sums.filter(
        ((pl.col("sum_area") - 1.0).abs() > tol) | ((pl.col("sum_pop") - 1.0).abs() > tol)
    )
    if bad.height > 0:
        sample = bad.head(5).to_dicts()
        raise ValueError(
            f"Violación de conservación de masa D-06 (Σ peso != 1 ± {tol}): {sample}"
        )


def compose_crosswalks(
    cw_ab: pl.DataFrame,
    cw_bc: pl.DataFrame,
    *,
    new_crosswalk_id: str,
) -> pl.DataFrame:
    """Compone A→B y B→C en A→C conservando masa exacta y componentes conexas."""
    validate_crosswalk_invariants(cw_ab)
    validate_crosswalk_invariants(cw_bc)

    from_ds = str(cw_ab["source_dataset_id"][0])
    to_ds = str(cw_bc["target_dataset_id"][0])

    joined = cw_ab.join(
        cw_bc,
        left_on=["target_dataset_id", "target_geo_id"],
        right_on=["source_dataset_id", "source_geo_id"],
        how="inner",
        suffix="_bc",
    )
    if joined.height == 0:
        raise ValueError("La composición A→B→C no produjo enlaces válidos.")

    aggregated = (
        joined.group_by(["source_geo_id", "target_geo_id_bc"])
        .agg(
            (pl.col("peso_area") * pl.col("peso_area_bc")).sum().alias("peso_area"),
            (pl.col("peso_poblacional") * pl.col("peso_poblacional_bc"))
            .sum()
            .alias("peso_poblacional"),
            pl.col("tipo_cambio").first().alias("tc_ab"),
            pl.col("tipo_cambio_bc").first().alias("tc_bc"),
            pl.col("norma_legal").drop_nulls().first().alias("norma_a"),
            pl.col("norma_legal_bc").drop_nulls().first().alias("norma_b"),
        )
        .rename({"target_geo_id_bc": "target_geo_id"})
        .sort(["source_geo_id", "target_geo_id"])
    )

    uf = _UnionFind()
    for row in aggregated.iter_rows(named=True):
        uf.union(f"S:{row['source_geo_id']}", f"T:{row['target_geo_id']}")

    comp_sources: dict[str, list[str]] = defaultdict(list)
    for row in aggregated.select("source_geo_id").unique().iter_rows(named=True):
        s_gid = str(row["source_geo_id"])
        comp_sources[uf.find(f"S:{s_gid}")].append(s_gid)

    comp_harm_id: dict[str, str] = {}
    for root, s_list in comp_sources.items():
        canon_code = min(s.split(":", 1)[-1] for s in s_list)
        comp_harm_id[root] = f"harm:{new_crosswalk_id}:{canon_code}"

    # Ajuste numérico final por fuente para garantizar tolerancia 1e-12 tras producto de flotantes
    rows_by_src: dict[str, list[dict[str, object]]] = defaultdict(list)
    for r in aggregated.to_dicts():
        rows_by_src[str(r["source_geo_id"])].append(r)

    final_records: list[dict[str, object]] = []
    for s_gid, items in sorted(rows_by_src.items()):
        areas = _normalize_weights_exact([_as_float(it["peso_area"]) for it in items])
        pops = _normalize_weights_exact([_as_float(it["peso_poblacional"]) for it in items])
        harm_id = comp_harm_id[uf.find(f"S:{s_gid}")]
        for idx, it in enumerate(items):
            tc = (
                CrosswalkTypeChange.SIN_CAMBIO.value
                if it["tc_ab"] == "sin_cambio" and it["tc_bc"] == "sin_cambio" and len(items) == 1
                else CrosswalkTypeChange.LIMITE_AJUSTADO.value
            )
            norma = it["norma_a"] or it["norma_b"]
            final_records.append(
                {
                    "crosswalk_id": new_crosswalk_id,
                    "source_dataset_id": from_ds,
                    "source_geo_id": s_gid,
                    "target_dataset_id": to_ds,
                    "target_geo_id": str(it["target_geo_id"]),
                    "harmonized_geo_id": harm_id,
                    "peso_area": float(areas[idx]),
                    "peso_poblacional": float(pops[idx]),
                    "tipo_cambio": tc,
                    "norma_legal": str(norma) if norma is not None else None,
                    "revisado_por": "automatico" if tc == "sin_cambio" else "composicion_crosswalk",
                }
            )

    out_df = pl.DataFrame(final_records, schema=CROSSWALK_POLARS_SCHEMA)
    validate_crosswalk_invariants(out_df)
    return out_df
