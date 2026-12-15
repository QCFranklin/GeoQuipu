"""Índice territorial en memoria y búsqueda difusa con `rapidfuzz` [ADR-18, ARCH-04 §5]."""

from __future__ import annotations

import threading
import unicodedata
from collections import OrderedDict
from pathlib import Path

import polars as pl
from pydantic import BaseModel
from rapidfuzz import fuzz

_ARTICLES_RE_TOKENS = {"de", "del", "la", "las", "el", "los", "san", "santa"}


def normalize_search_text(text: str) -> str:
    """Normaliza texto en español: minúsculas, sin tildes y espacios colapsados [ARCH-04 §5]."""
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    without_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = "".join(ch if (ch.isalnum() or ch.isspace()) else " " for ch in without_marks)
    return " ".join(cleaned.split())


class TerritoryEntry(BaseModel):
    """Entrada normalizada del diccionario geográfico en memoria."""

    dataset_id: str
    geo_id: str
    parent_geo_id: str | None = None
    geo_level: str
    codigo: str
    ubigeo: str | None = None
    cod_dpto: str | None = None
    cod_prov: str | None = None
    nombre: str
    nombre_busqueda: str
    nombre_dpto: str | None = None
    nombre_prov: str | None = None
    nombre_dist: str | None = None
    area: str | None = None
    region_natural: str | None = None
    lon: float | None = None
    lat: float | None = None
    bbox: list[float] | None = None
    area_km2: float | None = None


class TerritoryMatch(BaseModel):
    """Candidato territorial rankeado por `rapidfuzz`."""

    geo_id: str
    parent_geo_id: str | None = None
    geo_level: str
    codigo: str
    nombre: str
    nombre_prov: str | None = None
    nombre_dpto: str | None = None
    score: float


class TerritoryIndex:
    """Índice territorial en memoria por operativo cargado desde Parquet [ADR-18]."""

    def __init__(self, entries_by_dataset: dict[str, list[TerritoryEntry]] | None = None) -> None:
        self._entries_by_dataset: dict[str, list[TerritoryEntry]] = entries_by_dataset or {}
        self._by_id: dict[str, dict[str, TerritoryEntry]] = {}
        self._by_children: dict[str, dict[str, list[TerritoryEntry]]] = {}
        self._full_context: dict[str, dict[str, str]] = {}
        self._search_lock = threading.Lock()
        self._search_cache: OrderedDict[tuple[str, str, str, int], list[TerritoryMatch]] = (
            OrderedDict()
        )
        for dataset_id, items in self._entries_by_dataset.items():
            self._index_dataset(dataset_id, items)

    def _index_dataset(self, dataset_id: str, items: list[TerritoryEntry]) -> None:
        self._by_id[dataset_id] = {item.geo_id: item for item in items}
        children: dict[str, list[TerritoryEntry]] = {}
        full_ctx: dict[str, str] = {}
        for item in items:
            if item.parent_geo_id:
                children.setdefault(item.parent_geo_id, []).append(item)
            full_ctx[item.geo_id] = normalize_search_text(
                " ".join(p for p in (item.nombre, item.nombre_prov, item.nombre_dpto) if p)
            )
        self._by_children[dataset_id] = children
        self._full_context[dataset_id] = full_ctx

    @classmethod
    def from_release_dir(cls, release_dir: Path) -> TerritoryIndex:
        """Carga `diccionario_geografico.parquet` de todos los operativos presentes."""
        entries_by_dataset: dict[str, list[TerritoryEntry]] = {}
        if release_dir.is_dir():
            for child in sorted(release_dir.iterdir()):
                dict_path = child / "dict" / "diccionario_geografico.parquet"
                if child.is_dir() and dict_path.is_file():
                    entries_by_dataset[child.name] = cls._read_dict_parquet(child.name, dict_path)
        return cls(entries_by_dataset)

    @staticmethod
    def _read_dict_parquet(dataset_id: str, path: Path) -> list[TerritoryEntry]:
        df = pl.read_parquet(path)
        entries: list[TerritoryEntry] = []
        for row in df.iter_rows(named=True):
            nombre = str(row["nombre"])
            raw_norm = row.get("nombre_busqueda") or nombre
            raw_bbox = row.get("bbox")
            parsed_bbox = (
                [float(v) for v in raw_bbox]
                if isinstance(raw_bbox, list) and len(raw_bbox) == 4
                else None
            )
            entries.append(
                TerritoryEntry(
                    dataset_id=dataset_id,
                    geo_id=str(row["geo_id"]),
                    parent_geo_id=str(row["parent_geo_id"]) if row.get("parent_geo_id") else None,
                    geo_level=str(row["geo_level"]),
                    codigo=str(row["codigo"]),
                    ubigeo=str(row["ubigeo"]) if row.get("ubigeo") else None,
                    cod_dpto=str(row["cod_dpto"]) if row.get("cod_dpto") else None,
                    cod_prov=str(row["cod_prov"]) if row.get("cod_prov") else None,
                    nombre=nombre,
                    nombre_busqueda=normalize_search_text(str(raw_norm)),
                    nombre_dpto=str(row["nombre_dpto"]) if row.get("nombre_dpto") else None,
                    nombre_prov=str(row["nombre_prov"]) if row.get("nombre_prov") else None,
                    nombre_dist=str(row["nombre_dist"]) if row.get("nombre_dist") else None,
                    area=str(row["area"]) if row.get("area") else None,
                    region_natural=(
                        str(row["region_natural"]) if row.get("region_natural") else None
                    ),
                    lon=float(row["lon"]) if row.get("lon") is not None else None,
                    lat=float(row["lat"]) if row.get("lat") is not None else None,
                    bbox=parsed_bbox,
                    area_km2=float(row["area_km2"]) if row.get("area_km2") is not None else None,
                )
            )
        return entries

    def datasets(self) -> list[str]:
        return sorted(self._entries_by_dataset.keys())

    def get(self, dataset_id: str, geo_id: str) -> TerritoryEntry | None:
        return self._by_id.get(dataset_id, {}).get(geo_id)

    def children_of(self, dataset_id: str, geo_id: str) -> list[TerritoryEntry]:
        return list(self._by_children.get(dataset_id, {}).get(geo_id, []))

    def ancestors_of(self, dataset_id: str, geo_id: str) -> list[TerritoryEntry]:
        ancestors: list[TerritoryEntry] = []
        current = self.get(dataset_id, geo_id)
        seen: set[str] = {geo_id}
        while current and current.parent_geo_id and current.parent_geo_id not in seen:
            parent = self.get(dataset_id, current.parent_geo_id)
            if parent is None:
                break
            ancestors.append(parent)
            seen.add(parent.geo_id)
            current = parent
        return list(reversed(ancestors))

    def search(
        self,
        query: str,
        *,
        dataset_id: str,
        geo_level: str | None = None,
        limit: int = 10,
    ) -> list[TerritoryMatch]:
        entries = self._entries_by_dataset.get(dataset_id, [])
        if not entries:
            return []

        raw_trimmed = query.strip()
        cache_key = (dataset_id, geo_level or "", raw_trimmed, limit)
        with self._search_lock:
            cached = self._search_cache.get(cache_key)
            if cached is not None:
                self._search_cache.move_to_end(cache_key)
                return list(cached)

        if raw_trimmed in self._by_id.get(dataset_id, {}):
            item = self._by_id[dataset_id][raw_trimmed]
            if geo_level is None or item.geo_level == geo_level:
                exact_res = [
                    TerritoryMatch(
                        geo_id=item.geo_id,
                        parent_geo_id=item.parent_geo_id,
                        geo_level=item.geo_level,
                        codigo=item.codigo,
                        nombre=item.nombre,
                        nombre_prov=item.nombre_prov,
                        nombre_dpto=item.nombre_dpto,
                        score=100.0,
                    )
                ]
                with self._search_lock:
                    self._search_cache[cache_key] = exact_res
                    if len(self._search_cache) > 512:
                        self._search_cache.popitem(last=False)
                return list(exact_res)

        norm_q = normalize_search_text(raw_trimmed)
        if not norm_q:
            return []

        q_tokens = (
            [tok for tok in norm_q.split() if tok not in _ARTICLES_RE_TOKENS]
            or norm_q.split()
        )
        is_code = raw_trimmed.isdigit()

        scored: list[TerritoryMatch] = []
        level_priority = {"pais": 1.5, "departamento": 3.0, "provincia": 2.0, "distrito": 1.0}
        dataset_ctx = self._full_context.get(dataset_id, {})

        for item in entries:
            if geo_level and item.geo_level != geo_level:
                continue

            if is_code and (item.codigo == raw_trimmed or item.ubigeo == raw_trimmed):
                score = 100.0
            else:
                haystack = item.nombre_busqueda
                full_context = dataset_ctx.get(item.geo_id, haystack)
                if not (
                    norm_q in haystack
                    or norm_q in full_context
                    or any(tok in full_context for tok in q_tokens)
                ):
                    base = float(fuzz.token_set_ratio(norm_q, full_context))
                    if base < 65.0:
                        continue
                else:
                    base = float(fuzz.token_set_ratio(norm_q, haystack))
                    ctx_score = float(fuzz.token_set_ratio(norm_q, full_context))
                    base = max(base, ctx_score * 0.72)

                score = base
                if haystack == norm_q:
                    score += 12.0
                elif haystack.startswith(norm_q):
                    score += 5.0
                if geo_level is None:
                    score += level_priority.get(item.geo_level, 0.0)
                elif item.geo_level == geo_level:
                    score += 4.0

                score = min(100.0, round(score, 2))

            if score >= 55.0:
                scored.append(
                    TerritoryMatch(
                        geo_id=item.geo_id,
                        parent_geo_id=item.parent_geo_id,
                        geo_level=item.geo_level,
                        codigo=item.codigo,
                        nombre=item.nombre,
                        nombre_prov=item.nombre_prov,
                        nombre_dpto=item.nombre_dpto,
                        score=score,
                    )
                )

        scored.sort(key=lambda m: (-m.score, m.nombre, m.geo_id))
        top_matches = scored[:limit]
        with self._search_lock:
            self._search_cache[cache_key] = top_matches
            if len(self._search_cache) > 512:
                self._search_cache.popitem(last=False)
        return list(top_matches)
