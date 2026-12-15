"""Decodificación binaria en streaming desde `.dicX` + `.ptr`/`.rbf` hacia Parquet."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from geoquipu_etl.contracts import get_microdata_schema, validate_contract
from geoquipu_etl.extract.common import normalize_column_name
from geoquipu_etl.extract.redatam_csv import polars_to_python_encoding
from geoquipu_etl.extract.redatam_labels import ENTITY_ALIASES


@dataclass(frozen=True, slots=True)
class _DicxVariableSpec:
    col_name: str
    raw_name: str
    rbf_path: Path
    dataset_type: str
    dataset_size: int
    range_min: int | None
    range_max: int | None
    notappl: int | None
    missing: int | None


@dataclass(frozen=True, slots=True)
class _DicxEntitySpec:
    canonical_name: str
    raw_name: str
    ptr_path: Path
    variables: tuple[_DicxVariableSpec, ...]


def _resolve_dicx_member(base_dir: Path, raw_rel: str, lookup: dict[str, Path]) -> Path:
    cleaned = raw_rel.strip().replace("\\", "/").lstrip("./")
    direct = base_dir / cleaned
    if direct.is_file():
        return direct
    matched = lookup.get(Path(cleaned).name.lower())
    if matched is not None and matched.is_file():
        return matched
    raise FileNotFoundError(f"Archivo referenciado en `.dicX` no encontrado: {direct}")


def _parse_int_or_none(value: str | None) -> int | None:
    if value is None or not value.strip():
        return None
    try:
        return int(value.strip())
    except ValueError:
        return None


def _parse_dicx_entities(dicx_path: Path) -> dict[str, _DicxEntitySpec]:
    base_dir = dicx_path.parent
    lookup = {p.name.lower(): p for p in base_dir.iterdir() if p.is_file()}
    root_el = ET.fromstring(dicx_path.read_text(encoding="utf-8", errors="replace"))
    root_node = root_el.find("root")
    if root_node is None:
        raise ValueError(f"El diccionario XML `{dicx_path}` no contiene nodo `<root>`.")

    entities: dict[str, _DicxEntitySpec] = {}

    def _walk(node: ET.Element) -> None:
        raw_name = (node.findtext("name") or "").strip()
        canonical = ENTITY_ALIASES.get(raw_name.lower())
        raw_ptr = (node.findtext("filename") or "").strip()
        if canonical and raw_ptr:
            ptr_path = _resolve_dicx_member(base_dir, raw_ptr, lookup)
            vars_list: list[_DicxVariableSpec] = []
            seen_cols: set[str] = set()
            for var_el in node.findall("variable"):
                v_raw = (var_el.findtext("name") or "").strip()
                v_fn = (var_el.findtext("filename") or "").strip()
                if not v_raw or not v_fn:
                    continue
                col_name = normalize_column_name(v_raw)
                if col_name in seen_cols:
                    continue
                seen_cols.add(col_name)
                ds_type = (var_el.findtext("varDicChoice/datasetType") or "PCK").strip().upper()
                ds_size = int((var_el.findtext("varDicChoice/datasetSize") or "0").strip() or "0")
                vars_list.append(
                    _DicxVariableSpec(
                        col_name=col_name,
                        raw_name=v_raw,
                        rbf_path=_resolve_dicx_member(base_dir, v_fn, lookup),
                        dataset_type=ds_type,
                        dataset_size=ds_size,
                        range_min=_parse_int_or_none(var_el.findtext("range/rangeMin")),
                        range_max=_parse_int_or_none(var_el.findtext("range/rangeMax")),
                        notappl=_parse_int_or_none(var_el.findtext("notappl")),
                        missing=_parse_int_or_none(var_el.findtext("missing")),
                    )
                )
            entities[canonical] = _DicxEntitySpec(
                canonical_name=canonical,
                raw_name=raw_name,
                ptr_path=ptr_path,
                variables=tuple(vars_list),
            )
        for child in node.findall("entity"):
            _walk(child)

    _walk(root_node)
    return entities


def _decode_pck_slice(
    spec: _DicxVariableSpec,
    start: int,
    end: int,
    *,
    dtype: pl.DataType | type[pl.DataType] = pl.Int64,
) -> pl.Series:
    n_rows = end - start
    if n_rows <= 0:
        return pl.Series(spec.col_name, [], dtype=dtype)
    bits = spec.dataset_size
    start_bit = start * bits
    end_bit = end * bits
    word_start = start_bit // 32
    word_end = (end_bit + 31) // 32
    offset_bits = start_bit - word_start * 32

    words = np.memmap(spec.rbf_path, dtype="<u4", mode="r")[word_start:word_end]
    raw_bytes_be = words.astype(">u4").view(np.uint8)
    bit_stream = np.unpackbits(raw_bytes_be, bitorder="big")[
        offset_bits : offset_bits + n_rows * bits
    ].reshape(n_rows, bits)
    powers = 1 << np.arange(bits - 1, -1, -1, dtype=np.int64)
    vals = bit_stream @ powers

    invalid = np.zeros(n_rows, dtype=bool)
    if spec.range_min is not None:
        invalid |= vals < spec.range_min
    if spec.range_max is not None:
        invalid |= vals > spec.range_max
    if spec.notappl is not None:
        invalid |= vals == spec.notappl
    if spec.missing is not None:
        invalid |= vals == spec.missing

    if invalid.any():
        masked = vals.astype(np.float64)
        masked[invalid] = np.nan
        return pl.Series(spec.col_name, masked, nan_to_null=True).cast(dtype)
    return pl.Series(spec.col_name, vals, dtype=pl.Int64).cast(dtype)


def _decode_variable_slice(
    spec: _DicxVariableSpec,
    start: int,
    end: int,
    *,
    encoding: str,
) -> pl.Series:
    n_rows = end - start
    if spec.dataset_type == "PCK":
        target_dtype: type[pl.DataType] = (
            pl.Int64 if spec.col_name in {"c5p41", "s5_p3"} else pl.Int32
        )
        return _decode_pck_slice(spec, start, end, dtype=target_dtype)
    if spec.dataset_type == "DBL":
        if n_rows <= 0:
            return pl.Series(spec.col_name, [], dtype=pl.Float64)
        arr_dbl = np.memmap(spec.rbf_path, dtype="<f8", mode="r")[start:end]
        vals = np.array(arr_dbl, dtype=np.float64)
        return pl.Series(spec.col_name, vals, nan_to_null=True)
    if spec.dataset_type == "CHR":
        if n_rows <= 0:
            return pl.Series(spec.col_name, [], dtype=pl.String)
        width = spec.dataset_size
        py_enc = polars_to_python_encoding(encoding)
        with spec.rbf_path.open("rb") as fh:
            fh.seek(start * width)
            buf = fh.read(n_rows * width)
        items = [
            buf[i * width : (i + 1) * width].decode(py_enc, errors="replace").strip()
            for i in range(n_rows)
        ]
        return pl.Series(spec.col_name, items, dtype=pl.String)
    raise ValueError(
        f"Tipo de dataset REDATAM no soportado `{spec.dataset_type}` ({spec.col_name})."
    )


def extract_redatam_binary_partitions(
    dicx_path: Path,
    output_micro_dir: Path,
    *,
    dataset_id: str,
    ccdd_filter: str | None = None,
    encoding: str = "cp1252",
) -> dict[str, Any]:
    """Extrae en streaming desde `.dicX` + `.ptr`/`.rbf` particiones Parquet por `ccdd`."""
    entities = _parse_dicx_entities(dicx_path)
    required_hier = ("departamento", "provincia", "distrito", "viviendas", "hogares", "personas")
    missing_hier = [name for name in required_hier if name not in entities]
    if missing_hier:
        raise ValueError(f"Faltan entidades REDATAM {missing_hier} en `{dicx_path}`.")

    dpto_ent = entities["departamento"]
    prov_ent = entities["provincia"]
    dist_ent = entities["distrito"]
    viv_ent = entities["viviendas"]
    hog_ent = entities["hogares"]
    per_ent = entities["personas"]

    p_dpto = np.fromfile(dpto_ent.ptr_path, dtype="<u4")
    p_prov = np.fromfile(prov_ent.ptr_path, dtype="<u4")
    p_dist = np.fromfile(dist_ent.ptr_path, dtype="<u4")
    p_viv = np.fromfile(viv_ent.ptr_path, dtype="<u4")
    p_hog = np.fromfile(hog_ent.ptr_path, dtype="<u4")
    p_per = np.fromfile(per_ent.ptr_path, dtype="<u4")

    ccdd_spec = next(v for v in dpto_ent.variables if v.col_name == "ccdd")
    ccpp_spec = next(v for v in prov_ent.variables if v.col_name == "ccpp")
    ccdi_spec = next(v for v in dist_ent.variables if v.col_name == "ccdi")

    n_dptos = int(p_dpto[1]) - int(p_dpto[0]) if len(p_dpto) >= 2 else 0
    ccdd_codes = [
        c.zfill(2)
        for c in _decode_variable_slice(ccdd_spec, 0, n_dptos, encoding=encoding).to_list()
    ]
    n_provs = int(p_prov[-1]) if len(p_prov) else 0
    ccpp_codes = [
        c.zfill(2)
        for c in _decode_variable_slice(ccpp_spec, 0, n_provs, encoding=encoding).to_list()
    ]
    n_dists = int(p_dist[-1]) if len(p_dist) else 0
    ccdi_codes = [
        c.zfill(2)
        for c in _decode_variable_slice(ccdi_spec, 0, n_dists, encoding=encoding).to_list()
    ]

    totals = {"viviendas": 0, "hogares": 0, "personas": 0}
    artifacts: list[str] = []
    skip_code_cols = {"ubigeo", "ccdd", "ccpp", "ccdi", "id_vivienda", "id_hogar", "id_persona"}

    for d_idx, ccdd_code in enumerate(ccdd_codes):
        if ccdd_filter is not None and ccdd_code != ccdd_filter:
            continue

        dist_ubigeos: list[str] = []
        dist_viv_starts: list[int] = []
        dist_viv_ends: list[int] = []
        for pr_idx in range(int(p_prov[d_idx]), int(p_prov[d_idx + 1])):
            ccpp_code = ccpp_codes[pr_idx]
            for ds_idx in range(int(p_dist[pr_idx]), int(p_dist[pr_idx + 1])):
                ubigeo = f"{ccdd_code}{ccpp_code}{ccdi_codes[ds_idx]}"
                dist_ubigeos.append(ubigeo)
                dist_viv_starts.append(int(p_viv[ds_idx]))
                dist_viv_ends.append(int(p_viv[ds_idx + 1]))

        if not dist_viv_starts:
            continue
        v_start, v_end = dist_viv_starts[0], dist_viv_ends[-1]
        viv_counts_per_dist = np.array(dist_viv_ends, dtype=np.int64) - np.array(
            dist_viv_starts, dtype=np.int64
        )
        viv_ubigeos = np.repeat(np.array(dist_ubigeos, dtype=object), viv_counts_per_dist)
        viv_ids_num = np.arange(v_start + 1, v_end + 1, dtype=np.int64)

        viv_cols: dict[str, pl.Series] = {
            "ubigeo": pl.Series("ubigeo", viv_ubigeos.tolist(), dtype=pl.String),
            "ccdd": pl.Series("ccdd", [ccdd_code] * (v_end - v_start), dtype=pl.String),
            "id_vivienda": pl.Series("id_vivienda", viv_ids_num, dtype=pl.Int64).cast(pl.String),
        }
        for var_spec in viv_ent.variables:
            if var_spec.col_name in skip_code_cols:
                continue
            viv_cols[var_spec.col_name] = _decode_variable_slice(
                var_spec, v_start, v_end, encoding=encoding
            )
        viv_df = validate_contract(
            pl.DataFrame(viv_cols),
            get_microdata_schema("viviendas"),
            label=f"{dataset_id}.viviendas.{ccdd_code}",
        )

        hog_counts_per_viv = p_hog[v_start + 1 : v_end + 1].astype(np.int64) - p_hog[
            v_start:v_end
        ].astype(np.int64)
        h_start = int(p_hog[v_start])
        h_end = int(p_hog[v_end])
        hog_ubigeos = np.repeat(viv_ubigeos, hog_counts_per_viv)
        hog_viv_ids_num = np.repeat(viv_ids_num, hog_counts_per_viv)
        hog_ids_num = np.arange(h_start + 1, h_end + 1, dtype=np.int64)

        hog_cols: dict[str, pl.Series] = {
            "ubigeo": pl.Series("ubigeo", hog_ubigeos.tolist(), dtype=pl.String),
            "ccdd": pl.Series("ccdd", [ccdd_code] * (h_end - h_start), dtype=pl.String),
            "id_vivienda": pl.Series("id_vivienda", hog_viv_ids_num, dtype=pl.Int64).cast(
                pl.String
            ),
            "id_hogar": pl.Series("id_hogar", hog_ids_num, dtype=pl.Int64).cast(pl.String),
        }
        for var_spec in hog_ent.variables:
            if var_spec.col_name in skip_code_cols:
                continue
            hog_cols[var_spec.col_name] = _decode_variable_slice(
                var_spec, h_start, h_end, encoding=encoding
            )
        hog_df = validate_contract(
            pl.DataFrame(hog_cols),
            get_microdata_schema("hogares"),
            label=f"{dataset_id}.hogares.{ccdd_code}",
        )

        per_counts_per_hog = p_per[h_start + 1 : h_end + 1].astype(np.int64) - p_per[
            h_start:h_end
        ].astype(np.int64)
        q_start = int(p_per[h_start])
        q_end = int(p_per[h_end])
        per_ubigeos = np.repeat(hog_ubigeos, per_counts_per_hog)
        per_viv_ids_num = np.repeat(hog_viv_ids_num, per_counts_per_hog)
        per_hog_ids_num = np.repeat(hog_ids_num, per_counts_per_hog)
        per_ids_num = np.arange(q_start + 1, q_end + 1, dtype=np.int64)

        per_cols: dict[str, pl.Series] = {
            "ubigeo": pl.Series("ubigeo", per_ubigeos.tolist(), dtype=pl.String),
            "ccdd": pl.Series("ccdd", [ccdd_code] * (q_end - q_start), dtype=pl.String),
            "id_vivienda": pl.Series("id_vivienda", per_viv_ids_num, dtype=pl.Int64).cast(
                pl.String
            ),
            "id_hogar": pl.Series("id_hogar", per_hog_ids_num, dtype=pl.Int64).cast(pl.String),
            "id_persona": pl.Series("id_persona", per_ids_num, dtype=pl.Int64).cast(pl.String),
        }
        for var_spec in per_ent.variables:
            if var_spec.col_name in skip_code_cols:
                continue
            per_cols[var_spec.col_name] = _decode_variable_slice(
                var_spec, q_start, q_end, encoding=encoding
            )
        per_df = validate_contract(
            pl.DataFrame(per_cols),
            get_microdata_schema("personas"),
            label=f"{dataset_id}.personas.{ccdd_code}",
        )

        for tabla, df_part in (("viviendas", viv_df), ("hogares", hog_df), ("personas", per_df)):
            out_dir = output_micro_dir / tabla / f"ccdd={ccdd_code}"
            out_dir.mkdir(parents=True, exist_ok=True)
            out_path = out_dir / "part-0000.parquet"
            df_part.write_parquet(out_path, compression="zstd", compression_level=6)
            totals[tabla] += df_part.height
            artifacts.append(str(out_path))

    return {"counts": totals, "artifacts": artifacts}
