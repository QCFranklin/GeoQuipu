"""Extractor oficial vía WebServer REDATAM (`CPV2025DI`) para `canal_alternativo: cuadros`."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl

from geoquipu_etl.extract.redatam_web_client import (
    CPV2025DI_ENDPOINT,
    CPV2025DI_ORIGIN,
    RedatamWebClient,
    parse_redatam_table_html,
)
from geoquipu_etl.extract.redatam_web_spc import (
    CPV2025DI_SELS_PREFIX,
    SELS_BY_CCDD,
    append_metric_rows,
    build_spc_batches,
    row_sum_total,
    selection_clauses,
)
from geoquipu_etl.sources import load_control_distritos

CUADROS_METRIC_COLS = ("dataset_id", "metric_id", "ubigeo", "num", "den")


def fetch_censo_2025_cuadros(
    output_dir: Path,
    *,
    ccdd_filter: str | None = None,
    refresh: bool = False,
    client: RedatamWebClient | None = None,
) -> dict[str, Any]:
    """Descarga y cachea cuadros distritales oficiales de `CPV2025DI` para las 30 métricas."""
    output_dir.mkdir(parents=True, exist_ok=True)
    suffix = f"_ccdd_{ccdd_filter}" if ccdd_filter else ""
    out_parquet = output_dir / f"cpv2025di_metricas_distrito{suffix}.parquet"
    meta_path = output_dir / f"cpv2025di_cuadros_meta{suffix}.json"

    if out_parquet.is_file() and not refresh:
        df_cached = pl.read_parquet(out_parquet)
        return {
            "dataset_id": "censo_2025",
            "source_mode": "official_cuadros",
            "cached": True,
            "path": str(out_parquet),
            "rows": df_cached.height,
            "metrics": int(df_cached["metric_id"].n_unique()),
            "districts": int(df_cached["ubigeo"].n_unique()),
        }

    ctrl_df = load_control_distritos("censo_2025", ccdd_filter=ccdd_filter).sort("ubigeo_inei")
    ubigeos = ctrl_df["ubigeo_inei"].to_list()
    sel_line, sel_area = selection_clauses(ccdd_filter)
    web = client or RedatamWebClient()
    batches = build_spc_batches(sel_line)

    cache_dir = output_dir / f".cache{suffix}"
    if refresh and cache_dir.is_dir():
        shutil.rmtree(cache_dir, ignore_errors=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    def _cached(key: str, fn: Callable[[], Any]) -> Any:
        cfile = cache_dir / f"{key}.json"
        if cfile.is_file():
            return json.loads(cfile.read_text(encoding="utf-8"))
        val = fn()
        cfile.write_text(json.dumps(val, ensure_ascii=False), encoding="utf-8")
        return val

    records: list[dict[str, Any]] = []

    v1_tables = _cached("v_ocup_1", lambda: web.run_cmdset(batches["v_ocup_1"][0]))
    for idx, metric_id in enumerate(batches["v_ocup_1"][1]):
        override = v1_tables[0] if metric_id == "viv_agua_dentro_vivienda" else None
        append_metric_rows(
            records,
            ubigeos=ubigeos,
            metric_id=metric_id,
            table=v1_tables[idx],
            den_override=override,
        )

    v2_tables = _cached("v_ocup_2", lambda: web.run_cmdset(batches["v_ocup_2"][0]))
    append_metric_rows(records, ubigeos=ubigeos, metric_id="viv_piso_tierra", table=v2_tables[0])
    s2p8_tbl = v2_tables[1]
    for ub in ubigeos:
        srow = s2p8_tbl.get(ub) or {}
        c0 = float(srow.get("0", 0))
        c1 = float(srow.get("1", 0))
        c2 = float(srow.get("2", 0))
        den_s = c0 + c1 + c2
        records.append(
            {
                "dataset_id": "censo_2025",
                "metric_id": "viv_saneamiento_red_publica",
                "ubigeo": ub,
                "num": c1,
                "den": den_s,
            }
        )
        records.append(
            {
                "dataset_id": "censo_2025",
                "metric_id": "viv_sin_desague_ningun_tipo",
                "ubigeo": ub,
                "num": c2,
                "den": den_s,
            }
        )
    append_metric_rows(records, ubigeos=ubigeos, metric_id="viv_hacinamiento", table=v2_tables[2])

    agua_dias_tbl = _cached(
        "v_agua_dias",
        lambda: web.run_arealist(
            item="AREAVIV",
            variable="VIVIENDA.S2_P7",
            selection=sel_area,
            universe="VIVIENDA.NS1P14P15 <= 8",
            text_filter="VIVIENDA.S1_P16 = 1 AND VIVIENDA.S2_P5 = 1",
        ),
    )
    for ub in ubigeos:
        arow = agua_dias_tbl.get(ub) or {}
        yes_val = float(
            next((v for k, v in arow.items() if k.lower().startswith(("sí", "si"))), 0)
        )
        records.append(
            {
                "dataset_id": "censo_2025",
                "metric_id": "viv_agua_todos_dias",
                "ubigeo": ub,
                "num": yes_val,
                "den": row_sum_total(arow),
            }
        )

    v_improv = _cached("v_improv", lambda: web.run_cmdset(batches["v_improv"][0])[0])
    append_metric_rows(
        records, ubigeos=ubigeos, metric_id="viv_improvisada_o_inadecuada", table=v_improv
    )

    h_tables = _cached("h_ocup", lambda: web.run_cmdset(batches["h_ocup"][0]))
    for idx, metric_id in enumerate(batches["h_ocup"][1]):
        append_metric_rows(records, ubigeos=ubigeos, metric_id=metric_id, table=h_tables[idx])

    p_simple_tables = _cached("p_simple", lambda: web.run_cmdset(batches["p_simple"][0]))
    edad_tbl = p_simple_tables[0]
    for ub in ubigeos:
        erow = edad_tbl.get(ub) or {}
        g1 = float(erow.get("1", 0))
        g2 = float(erow.get("2", 0))
        g3 = float(erow.get("3", 0))
        g4 = float(erow.get("4", 0))
        records.append(
            {
                "dataset_id": "censo_2025",
                "metric_id": "pob_adulta_mayor",
                "ubigeo": ub,
                "num": g3 + g4,
                "den": g1 + g2 + g3 + g4,
            }
        )
        records.append(
            {
                "dataset_id": "censo_2025",
                "metric_id": "pob_razon_dependencia_demografica",
                "ubigeo": ub,
                "num": g1 + g4,
                "den": g2 + g3,
            }
        )
    for idx, metric_id in enumerate(batches["p_simple"][1][1:], start=1):
        append_metric_rows(
            records, ubigeos=ubigeos, metric_id=metric_id, table=p_simple_tables[idx]
        )

    p_edad_tables = _cached("p_edad", lambda: web.run_cmdset(batches["p_edad"][0]))
    for idx, metric_id in enumerate(batches["p_edad"][1]):
        append_metric_rows(records, ubigeos=ubigeos, metric_id=metric_id, table=p_edad_tables[idx])

    wg_valid = " AND ".join(
        f"POBLACION.S5_P8_{i} >= 1 AND POBLACION.S5_P8_{i} <= 4" for i in range(1, 8)
    )
    wg_sev = " OR ".join(f"POBLACION.S5_P8_{i} >= 3" for i in range(1, 8))
    sel_block = f"    {sel_line}\n" if sel_line else ""
    spc_discap_num = (
        f"RUNDEF Job\n{sel_block}"
        f"    UNIVERSE ({wg_sev}) AND {wg_valid}\n"
        "TABLE T1 AS AREALIST OF DISTRITO, POBLACION.S5_P2 TOTAL\n"
    )
    spc_discap_den = (
        f"RUNDEF Job\n{sel_block}"
        f"    UNIVERSE {wg_valid}\n"
        "TABLE T1 AS AREALIST OF DISTRITO, POBLACION.S5_P2 TOTAL\n"
    )
    discap_num = _cached("p_discap_num", lambda: web.run_cmdset(spc_discap_num)[0])
    discap_den = _cached("p_discap_den", lambda: web.run_cmdset(spc_discap_den)[0])
    for ub in ubigeos:
        records.append(
            {
                "dataset_id": "censo_2025",
                "metric_id": "pob_con_discapacidad",
                "ubigeo": ub,
                "num": row_sum_total(discap_num.get(ub)),
                "den": row_sum_total(discap_den.get(ub)),
            }
        )

    orig_clauses = " OR ".join(
        f"POBLACION.S5_P16_{i} = 1" for i in [*range(1, 7), *range(11, 54)]
    )
    all_lang_clauses = " OR ".join(
        f"POBLACION.S5_P16_{i} = 1" for i in [*range(1, 10), *range(11, 54)]
    )
    lang_ccdds = [ccdd_filter] if ccdd_filter else sorted(SELS_BY_CCDD)
    lang_num: dict[str, dict[str, int]] = {}
    lang_den: dict[str, dict[str, int]] = {}
    for code in lang_ccdds:
        dept_sel = SELS_BY_CCDD[code]
        part = _cached(
            f"p_lengua_{code}",
            lambda s=dept_sel: {
                "num": web.run_arealist(
                    item="AREAPOB",
                    variable="POBLACION.S5_P2",
                    selection=s,
                    text_filter=f"POBLACION.S5_P3 >= 3 AND ({orig_clauses})",
                ),
                "den": web.run_arealist(
                    item="AREAPOB",
                    variable="POBLACION.S5_P2",
                    selection=s,
                    text_filter=f"POBLACION.S5_P3 >= 3 AND ({all_lang_clauses})",
                ),
            },
        )
        lang_num.update(part["num"])
        lang_den.update(part["den"])

    for ub in ubigeos:
        records.append(
            {
                "dataset_id": "censo_2025",
                "metric_id": "pob_lengua_materna_originaria",
                "ubigeo": ub,
                "num": row_sum_total(lang_num.get(ub)),
                "den": row_sum_total(lang_den.get(ub)),
            }
        )

    df_out = (
        pl.DataFrame(
            records,
            schema={
                "dataset_id": pl.String,
                "metric_id": pl.String,
                "ubigeo": pl.String,
                "num": pl.Float64,
                "den": pl.Float64,
            },
        )
        .sort(["metric_id", "ubigeo"])
    )
    df_out.write_parquet(out_parquet, compression="zstd", compression_level=6)
    shutil.rmtree(cache_dir, ignore_errors=True)

    meta = {
        "dataset_id": "censo_2025",
        "source": "INEI REDATAM WebServer CPV2025DI (redatamcpv2025.inei.gob.pe; corte 2026-07-15)",
        "source_mode": "official_cuadros",
        "ccdd_filter": ccdd_filter,
        "fetched_at_utc": datetime.now(UTC).isoformat(),
        "rows": df_out.height,
        "metrics": int(df_out["metric_id"].n_unique()),
        "districts": int(df_out["ubigeo"].n_unique()),
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        **meta,
        "cached": False,
        "path": str(out_parquet),
    }


__all__ = [
    "CPV2025DI_ENDPOINT",
    "CPV2025DI_ORIGIN",
    "CPV2025DI_SELS_PREFIX",
    "CUADROS_METRIC_COLS",
    "RedatamWebClient",
    "fetch_censo_2025_cuadros",
    "parse_redatam_table_html",
]
