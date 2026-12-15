"""Lectura tipada de CSVs exportados por REDATAM e hidratación de jerarquía UBIGEO."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import polars as pl

from geoquipu_etl.contracts import (
    ContractValidationError,
    assert_code_columns_string,
    get_microdata_schema,
    validate_contract,
)
from geoquipu_etl.extract.common import (
    DEFAULT_CODE_WIDTHS,
    force_string_code_columns,
    normalize_column_name,
    normalize_column_names,
)
from geoquipu_etl.extract.redatam_labels import ENTITY_ALIASES


def polars_to_python_encoding(encoding: str) -> str:
    """Mapea alias de codificación hacia nombres estándar de Python."""
    norm = encoding.strip().lower()
    if norm in {"utf8", "utf-8"}:
        return "utf-8"
    if norm in {"cp1252", "windows-1252"}:
        return "cp1252"
    if norm in {"latin1", "iso-8859-1"}:
        return "latin-1"
    return norm


def _detect_separator_and_headers(csv_path: Path, encoding: str) -> tuple[str, list[str]]:
    with csv_path.open("rb") as f:
        first_line_bytes = f.readline()
    first_line = first_line_bytes.decode(polars_to_python_encoding(encoding), errors="replace")
    sep = ";" if first_line.count(";") >= first_line.count(",") else ","
    headers = [h.strip().strip('"').strip("'") for h in first_line.strip("\r\n").split(sep)]
    return sep, headers


def _read_csv_forcing_codes(
    csv_path: Path,
    *,
    encoding: str,
    code_widths: Mapping[str, int] | None = None,
) -> pl.DataFrame:
    sep, raw_headers = _detect_separator_and_headers(csv_path, encoding)
    widths = dict(DEFAULT_CODE_WIDTHS)
    if code_widths:
        widths.update({normalize_column_name(k): v for k, v in code_widths.items()})

    schema_overrides: dict[str, pl.DataType] = {}
    for raw_h in raw_headers:
        norm = normalize_column_name(raw_h)
        if (
            norm in widths
            or norm.endswith("_ref_id")
            or norm.startswith(("id_", "cod_"))
            or norm in {"distrito", "provincia", "provinci", "departamento", "departam"}
        ):
            schema_overrides[raw_h] = pl.String()

    norm_enc = encoding.strip().lower()
    if norm_enc in {"utf8", "utf-8"}:
        try:
            df = pl.read_csv(
                csv_path,
                separator=sep,
                schema_overrides=schema_overrides,
                encoding="utf8",
                try_parse_dates=False,
            )
        except pl.exceptions.ComputeError:
            raw_text = csv_path.read_bytes().decode("cp1252")
            df = pl.read_csv(
                raw_text.encode("utf-8"),
                separator=sep,
                schema_overrides=schema_overrides,
                encoding="utf8",
                try_parse_dates=False,
            )
    else:
        py_enc = polars_to_python_encoding(encoding)
        raw_text = csv_path.read_bytes().decode(py_enc)
        df = pl.read_csv(
            raw_text.encode("utf-8"),
            separator=sep,
            schema_overrides=schema_overrides,
            encoding="utf8",
            try_parse_dates=False,
        )

    df = normalize_column_names(df)
    return force_string_code_columns(df, code_widths=widths)


def _find_col(df: pl.DataFrame, candidates: tuple[str, ...]) -> str | None:
    for c in candidates:
        if c in df.columns:
            return c
    return None


def _attach_territorial_from_hierarchy(
    tables: dict[str, pl.DataFrame],
) -> dict[str, pl.DataFrame]:
    """Enlaza jerarquía REDATAM (`Departam → Provinci → Distrito → Vivienda → Hogar → POB`)."""
    dist_df = tables.get("distrito")
    prov_df = tables.get("provincia")
    dpto_df = tables.get("departamento")

    if dist_df is not None:
        d_ref = _find_col(dist_df, ("distrito_ref_id", "dist_ref_id"))
        p_fk = _find_col(dist_df, ("provinci_ref_id", "provincia_ref_id"))
        if prov_df is not None and p_fk:
            p_pk = _find_col(prov_df, ("provinci_ref_id", "provincia_ref_id"))
            dp_fk = _find_col(prov_df, ("departam_ref_id", "departamento_ref_id"))
            if dpto_df is not None and dp_fk:
                dp_pk = _find_col(dpto_df, ("departam_ref_id", "departamento_ref_id"))
                dpto_code_col = _find_col(dpto_df, ("ccdd", "codigo", "departam", "departamento"))
                if dp_pk and dpto_code_col:
                    prov_df = prov_df.join(
                        dpto_df.select(
                            pl.col(dp_pk),
                            pl.col(dpto_code_col).str.zfill(2).alias("_hier_ccdd"),
                        ),
                        left_on=dp_fk,
                        right_on=dp_pk,
                        how="left",
                    )
            if p_pk:
                prov_select = [pl.col(p_pk)]
                prov_code_col = _find_col(prov_df, ("ccpp", "codigo", "provinci", "provincia"))
                if prov_code_col:
                    prov_select.append(pl.col(prov_code_col).str.zfill(2).alias("_hier_ccpp"))
                if "_hier_ccdd" in prov_df.columns:
                    prov_select.append(pl.col("_hier_ccdd"))
                dist_df = dist_df.join(
                    prov_df.select(prov_select), left_on=p_fk, right_on=p_pk, how="left"
                )

        if d_ref and "ubigeo" not in dist_df.columns:
            dist_ubigeo_col = _find_col(dist_df, ("ubigeo", "ubigeo_inei", "iddist", "codigo"))
            ccdi_col = _find_col(dist_df, ("ccdi", "distrito"))
            if dist_ubigeo_col:
                dist_df = dist_df.with_columns(
                    pl.col(dist_ubigeo_col).str.zfill(6).alias("ubigeo")
                )
            elif ccdi_col and "_hier_ccdd" in dist_df.columns and "_hier_ccpp" in dist_df.columns:
                dist_df = dist_df.with_columns(
                    (
                        pl.col("_hier_ccdd")
                        + pl.col("_hier_ccpp")
                        + pl.col(ccdi_col).str.zfill(2)
                    ).alias("ubigeo")
                )
        if "ubigeo" in dist_df.columns and "ccdd" not in dist_df.columns:
            dist_df = dist_df.with_columns(pl.col("ubigeo").str.slice(0, 2).alias("ccdd"))
        tables["distrito"] = dist_df

    viv = tables.get("viviendas")
    if viv is not None:
        if "ubigeo" not in viv.columns:
            if {"ccdd", "ccpp", "ccdi"}.issubset(set(viv.columns)):
                viv = viv.with_columns(
                    (pl.col("ccdd") + pl.col("ccpp") + pl.col("ccdi")).alias("ubigeo")
                )
            elif dist_df is not None:
                v_dist_fk = _find_col(viv, ("distrito_ref_id", "dist_ref_id"))
                d_pk = _find_col(dist_df, ("distrito_ref_id", "dist_ref_id"))
                if v_dist_fk and d_pk and "ubigeo" in dist_df.columns:
                    viv = viv.join(
                        dist_df.select([d_pk, "ubigeo"]),
                        left_on=v_dist_fk,
                        right_on=d_pk,
                        how="left",
                    )
        if "ubigeo" in viv.columns and "ccdd" not in viv.columns:
            viv = viv.with_columns(pl.col("ubigeo").str.slice(0, 2).alias("ccdd"))
        if "id_vivienda" not in viv.columns:
            v_pk = _find_col(viv, ("vivienda_ref_id", "viv_ref_id", "vivienda"))
            if v_pk:
                viv = viv.with_columns(pl.col(v_pk).alias("id_vivienda"))
        tables["viviendas"] = viv

    hog = tables.get("hogares")
    if hog is not None:
        if viv is not None and ("ubigeo" not in hog.columns or "id_vivienda" not in hog.columns):
            h_viv_fk = _find_col(hog, ("vivienda_ref_id", "viv_ref_id"))
            v_pk = _find_col(viv, ("vivienda_ref_id", "viv_ref_id", "id_vivienda"))
            if h_viv_fk and v_pk and "ubigeo" in viv.columns:
                join_cols = [v_pk, "ubigeo", "ccdd"]
                if "id_vivienda" not in join_cols:
                    join_cols.append("id_vivienda")
                hog = hog.join(
                    viv.select(list(dict.fromkeys(join_cols))).rename(
                        {"id_vivienda": "_viv_id_vivienda"}
                        if v_pk != "id_vivienda" and "id_vivienda" in hog.columns
                        else {}
                    ),
                    left_on=h_viv_fk,
                    right_on=v_pk,
                    how="left",
                )
                if "id_vivienda" not in hog.columns:
                    hog = hog.with_columns(pl.col(h_viv_fk).alias("id_vivienda"))
        if "ubigeo" not in hog.columns and {"ccdd", "ccpp", "ccdi"}.issubset(set(hog.columns)):
            hog = hog.with_columns(
                (pl.col("ccdd") + pl.col("ccpp") + pl.col("ccdi")).alias("ubigeo")
            )
        if "ubigeo" in hog.columns and "ccdd" not in hog.columns:
            hog = hog.with_columns(pl.col("ubigeo").str.slice(0, 2).alias("ccdd"))
        if "id_hogar" not in hog.columns:
            h_pk = _find_col(hog, ("hogar_ref_id", "hog_ref_id", "hogar"))
            if h_pk:
                hog = hog.with_columns(pl.col(h_pk).alias("id_hogar"))
        tables["hogares"] = hog

    pob = tables.get("personas")
    if pob is not None:
        if hog is not None and (
            "ubigeo" not in pob.columns
            or "id_vivienda" not in pob.columns
            or "id_hogar" not in pob.columns
        ):
            p_hog_fk = _find_col(pob, ("hogar_ref_id", "hog_ref_id"))
            h_pk = _find_col(hog, ("hogar_ref_id", "hog_ref_id", "id_hogar"))
            if p_hog_fk and h_pk and {"ubigeo", "ccdd", "id_vivienda"}.issubset(set(hog.columns)):
                cols = list(dict.fromkeys([h_pk, "ubigeo", "ccdd", "id_vivienda"]))
                pob = pob.join(hog.select(cols), left_on=p_hog_fk, right_on=h_pk, how="left")
                if "id_hogar" not in pob.columns:
                    pob = pob.with_columns(pl.col(p_hog_fk).alias("id_hogar"))
        if "ubigeo" not in pob.columns and {"ccdd", "ccpp", "ccdi"}.issubset(set(pob.columns)):
            pob = pob.with_columns(
                (pl.col("ccdd") + pl.col("ccpp") + pl.col("ccdi")).alias("ubigeo")
            )
        if "ubigeo" in pob.columns and "ccdd" not in pob.columns:
            pob = pob.with_columns(pl.col("ubigeo").str.slice(0, 2).alias("ccdd"))
        if "id_persona" not in pob.columns:
            p_pk = _find_col(
                pob, ("poblacio_ref_id", "poblacion_ref_id", "pob_ref_id", "persona_ref_id")
            )
            if p_pk:
                pob = pob.with_columns(pl.col(p_pk).alias("id_persona"))
        tables["personas"] = pob

    return tables


def extract_redatam_csv_dir(
    csv_dir: Path,
    dataset_id: str,
    *,
    encoding: str = "utf-8",
    ccdd_filter: str | None = None,
    code_widths: Mapping[str, int] | None = None,
) -> dict[str, pl.DataFrame]:
    """Lee CSVs exportados por REDATAM forzando códigos como texto y validando contratos."""
    if not csv_dir.is_dir():
        raise FileNotFoundError(f"No existe el directorio CSV REDATAM: {csv_dir}")

    raw_tables: dict[str, pl.DataFrame] = {}
    for csv_path in sorted(csv_dir.glob("*.csv")):
        canonical = ENTITY_ALIASES.get(csv_path.stem.lower())
        if canonical is None:
            continue
        raw_tables[canonical] = _read_csv_forcing_codes(
            csv_path, encoding=encoding, code_widths=code_widths
        )

    if not raw_tables:
        raise FileNotFoundError(
            f"No se encontraron archivos CSV de entidades REDATAM en {csv_dir}"
        )

    resolved = _attach_territorial_from_hierarchy(raw_tables)
    extracted: dict[str, pl.DataFrame] = {}

    for tabla in ("viviendas", "hogares", "personas"):
        df = resolved.get(tabla)
        if df is None:
            continue
        if ccdd_filter is not None:
            if "ccdd" not in df.columns:
                raise ContractValidationError(
                    f"No se puede filtrar por ccdd={ccdd_filter!r} en {tabla}: falta columna ccdd."
                )
            df = df.filter(pl.col("ccdd") == ccdd_filter)

        assert_code_columns_string(
            df, ["ubigeo", "ccdd", "ccpp", "ccdi", "id_vivienda", "id_hogar", "id_persona"]
        )
        extracted[tabla] = validate_contract(
            df, get_microdata_schema(tabla), label=f"{dataset_id}.{tabla}"
        )

    return extracted
