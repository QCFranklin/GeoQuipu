"""Programas SPC por lotes y utilidades de conteo para cuadros `CPV2025DI`."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

CPV2025DI_SELS_PREFIX = r"C:\servers\inei\redbin\RpBases\censos\CPV2025DI"

SELS_BY_CCDD: dict[str, str] = {
    "01": r"sels\Amazonas.sel",
    "02": r"sels\Ancash.sel",
    "03": r"sels\Apurimac.sel",
    "04": r"sels\Arequipa.sel",
    "05": r"sels\Ayacucho.sel",
    "06": r"sels\Cajamarca.sel",
    "07": r"sels\Callao.sel",
    "08": r"sels\Cusco.sel",
    "09": r"sels\Huancavelica.sel",
    "10": r"sels\Huanuco.sel",
    "11": r"sels\Ica.sel",
    "12": r"sels\Junin.sel",
    "13": r"sels\LaLibertad.sel",
    "14": r"sels\Lambayeque.sel",
    "16": r"sels\Loreto.sel",
    "17": r"sels\MadredeDios.sel",
    "18": r"sels\Moquegua.sel",
    "19": r"sels\Pasco.sel",
    "20": r"sels\Piura.sel",
    "21": r"sels\Puno.sel",
    "22": r"sels\SanMartin.sel",
    "23": r"sels\Tacna.sel",
    "24": r"sels\Tumbes.sel",
    "25": r"sels\Ucayali.sel",
    "26": r"sels\RegLima.sel",
    "27": r"sels\ResLima.sel",
}


def binary_num_den(row: dict[str, int] | None) -> tuple[float, float]:
    """Calcula `(numerador, denominador)` de una fila recodificada 0/1."""
    if not row:
        return 0.0, 0.0
    n0 = float(row.get("0", 0))
    n1 = float(row.get("1", 0))
    if "0" in row or "1" in row:
        return n1, n0 + n1
    total = float(row.get("Total", 0))
    return 0.0, total


def row_sum_total(row: dict[str, int] | None) -> float:
    """Extrae el total de fila de una tabla REDATAM."""
    if not row:
        return 0.0
    if "Total" in row:
        return float(row["Total"])
    return float(sum(row.values()))


def selection_clauses(ccdd_filter: str | None) -> tuple[str, str]:
    """Devuelve `(línea SELECTION SPC, argumento SELECTION AreaList)` para un `ccdd`."""
    if ccdd_filter is None:
        return "", "ALL"
    rel_sel = SELS_BY_CCDD.get(ccdd_filter)
    if rel_sel is None:
        raise ValueError(f"Código `ccdd` sin selector conocido en CPV2025DI: {ccdd_filter!r}.")
    return f"SELECTION '{CPV2025DI_SELS_PREFIX}\\{rel_sel}'", rel_sel


def build_spc_batches(sel_line: str) -> dict[str, tuple[str, tuple[str, ...]]]:
    """Genera los scripts SPC agrupados por universo y entidad censal CPV2025DI."""
    sel_block = f"    {sel_line}\n" if sel_line else ""
    spc_v_ocup_1 = (
        f"RUNDEF Job\n{sel_block}"
        "    UNIVERSE VIVIENDA.NS1P14P15 <= 8 AND VIVIENDA.S1_P16 = 1\n\n"
        "DEFINE VIVIENDA.M_AGUA_RED\n    AS RECODE VIVIENDA.S2_P5\n    (1 = 1)\n"
        "    (2 - 7 = 0)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "DEFINE VIVIENDA.M_DENTRO\n    AS RECODE VIVIENDA.S2_P5_1_1\n    (1 = 1)\n"
        "    (2 = 0)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "DEFINE VIVIENDA.M_ELEC\n    AS RECODE VIVIENDA.S2_P9\n    (1 = 1)\n"
        "    (2 - 6 = 0)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "DEFINE VIVIENDA.M_PARED\n    AS RECODE VIVIENDA.S2_P1\n    (1 - 2 = 1)\n"
        "    (3 - 10 = 0)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "TABLE T1 AS AREALIST OF DISTRITO, VIVIENDA.M_AGUA_RED TOTAL\n"
        "TABLE T2 AS AREALIST OF DISTRITO, VIVIENDA.M_DENTRO TOTAL\n"
        "TABLE T3 AS AREALIST OF DISTRITO, VIVIENDA.M_ELEC TOTAL\n"
        "TABLE T4 AS AREALIST OF DISTRITO, VIVIENDA.M_PARED TOTAL\n"
    )
    spc_v_ocup_2 = (
        f"RUNDEF Job\n{sel_block}"
        "    UNIVERSE VIVIENDA.NS1P14P15 <= 8 AND VIVIENDA.S1_P16 = 1\n\n"
        "DEFINE VIVIENDA.M_TIERRA\n    AS RECODE VIVIENDA.S2_P3\n    (6 = 1)\n"
        "    (1 - 5 = 0)\n    (7 = 0)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "DEFINE VIVIENDA.M_S2P8\n    AS RECODE VIVIENDA.S2_P8\n    (1 - 2 = 1)\n"
        "    (6 - 7 = 2)\n    (3 - 5 = 0)\n    (8 = 0)\n    RANGE 0 - 2\n    TYPE INTEGER\n\n"
        "DEFINE VIVIENDA.NPERS\n    AS COUNT POBLACION\n    TYPE INTEGER\n\n"
        "DEFINE VIVIENDA.EXC_HAC\n    AS VIVIENDA.NPERS - 3 * VIVIENDA.S2_P4\n"
        "    FOR VIVIENDA.S2_P4 >= 1 AND VIVIENDA.S2_P4 <= 15\n    TYPE INTEGER\n\n"
        "DEFINE VIVIENDA.M_HACINA\n    AS RECODE VIVIENDA.EXC_HAC\n    (-999 - 0 = 0)\n"
        "    (1 - 9999 = 1)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "TABLE T1 AS AREALIST OF DISTRITO, VIVIENDA.M_TIERRA TOTAL\n"
        "TABLE T2 AS AREALIST OF DISTRITO, VIVIENDA.M_S2P8 TOTAL\n"
        "TABLE T3 AS AREALIST OF DISTRITO, VIVIENDA.M_HACINA TOTAL\n"
    )
    spc_v_improv = (
        f"RUNDEF Job\n{sel_block}"
        "    UNIVERSE VIVIENDA.NS1P14P15 <= 8\n\n"
        "DEFINE VIVIENDA.M_IMPROV\n    AS RECODE VIVIENDA.NS1P14P15\n    (5 - 7 = 1)\n"
        "    (1 - 4 = 0)\n    (8 = 0)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "TABLE T1 AS AREALIST OF DISTRITO, VIVIENDA.M_IMPROV TOTAL\n"
    )
    spc_h_ocup = (
        f"RUNDEF Job\n{sel_block}"
        "    UNIVERSE VIVIENDA.NS1P14P15 <= 8 AND VIVIENDA.S1_P16 = 1\n\n"
        "DEFINE HOGAR.M_PROP_TIT\n    AS RECODE HOGAR.S3_P1\n    (3 = 1)\n"
        "    (1 - 2 = 0)\n    (4 - 6 = 0)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "DEFINE HOGAR.M_ALQUIL\n    AS RECODE HOGAR.S3_P1\n    (1 = 1)\n"
        "    (2 - 6 = 0)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "DEFINE HOGAR.M_JEFA\n    AS RECODE HOGAR.SEXJEF\n    (2 = 1)\n"
        "    (1 = 0)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "DEFINE HOGAR.SOL_CNT\n"
        "    AS HOGAR.S3_P3_2 + HOGAR.S3_P3_5 + HOGAR.S3_P3_6 + HOGAR.S3_P3_7\n"
        "    FOR HOGAR.S3_P3_8 = 0\n    TYPE INTEGER\n\n"
        "DEFINE HOGAR.M_SOL\n    AS RECODE HOGAR.SOL_CNT\n    (0 = 0)\n"
        "    (1 - 4 = 1)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "DEFINE HOGAR.CLN_RAW\n"
        "    AS (HOGAR.S3_P3_1 + HOGAR.S3_P3_3 + HOGAR.S3_P3_4)"
        " - 10 * (HOGAR.S3_P3_2 + HOGAR.S3_P3_5 + HOGAR.S3_P3_6 + HOGAR.S3_P3_7)\n"
        "    FOR HOGAR.S3_P3_8 = 0\n    TYPE INTEGER\n\n"
        "DEFINE HOGAR.M_CLN\n    AS RECODE HOGAR.CLN_RAW\n    (-99 - 0 = 0)\n"
        "    (1 - 3 = 1)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "DEFINE POBLACION.ES_612NO\n    AS RECODE POBLACION.S5_P11\n    (2 = 1)\n"
        "    (1 = 0)\n    FOR POBLACION.S5_P3 >= 6 AND POBLACION.S5_P3 <= 12\n    TYPE INTEGER\n\n"
        "DEFINE HOGAR.N612NO\n    AS SUM POBLACION.ES_612NO\n    TYPE INTEGER\n\n"
        "DEFINE HOGAR.M_NBI4\n    AS RECODE HOGAR.N612NO\n    (0 = 0)\n"
        "    (1 - 99 = 1)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "DEFINE HOGAR.COMP_SUM\n"
        "    AS (2 - HOGAR.S3_P4_8) + (2 - HOGAR.S3_P4_9) + (2 - HOGAR.S3_P4_10)\n"
        "    FOR (HOGAR.S3_P4_8 >= 1 AND HOGAR.S3_P4_8 <= 2)"
        " AND (HOGAR.S3_P4_9 >= 1 AND HOGAR.S3_P4_9 <= 2)"
        " AND (HOGAR.S3_P4_10 >= 1 AND HOGAR.S3_P4_10 <= 2)\n    TYPE INTEGER\n\n"
        "DEFINE HOGAR.M_COMP\n    AS RECODE HOGAR.COMP_SUM\n    (0 = 0)\n"
        "    (1 - 3 = 1)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "DEFINE HOGAR.NET_SUM\n    AS (2 - HOGAR.S3_P4_13) + (2 - HOGAR.S3_P4_14)\n"
        "    FOR (HOGAR.S3_P4_13 >= 1 AND HOGAR.S3_P4_13 <= 2)"
        " AND (HOGAR.S3_P4_14 >= 1 AND HOGAR.S3_P4_14 <= 2)\n    TYPE INTEGER\n\n"
        "DEFINE HOGAR.M_NET\n    AS RECODE HOGAR.NET_SUM\n    (0 = 0)\n"
        "    (1 - 2 = 1)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "TABLE T1 AS AREALIST OF DISTRITO, HOGAR.M_PROP_TIT TOTAL\n"
        "TABLE T2 AS AREALIST OF DISTRITO, HOGAR.M_ALQUIL TOTAL\n"
        "TABLE T3 AS AREALIST OF DISTRITO, HOGAR.M_JEFA TOTAL\n"
        "TABLE T4 AS AREALIST OF DISTRITO, HOGAR.M_SOL TOTAL\n"
        "TABLE T5 AS AREALIST OF DISTRITO, HOGAR.M_CLN TOTAL\n"
        "TABLE T6 AS AREALIST OF DISTRITO, HOGAR.M_NBI4 TOTAL\n"
        "TABLE T7 AS AREALIST OF DISTRITO, HOGAR.M_COMP TOTAL\n"
        "TABLE T8 AS AREALIST OF DISTRITO, HOGAR.M_NET TOTAL\n"
    )
    spc_p_simple = (
        f"RUNDEF Job\n{sel_block}\n"
        "DEFINE POBLACION.M_EDAD\n    AS RECODE POBLACION.EDQUINQ\n"
        "    (1 - 3 = 1)\n    (4 - 12 = 2)\n    (13 = 3)\n    (14 - 18 = 4)\n"
        "    RANGE 1 - 4\n    TYPE INTEGER\n\n"
        "DEFINE POBLACION.M_DNI\n    AS RECODE POBLACION.S5_P9_DNI_N\n"
        "    (1 = 1)\n    (0 = 0)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "DEFINE POBLACION.M_SIS\n    AS RECODE POBLACION.S5_P7_1\n"
        "    (1 = 1)\n    (0 = 0)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "DEFINE POBLACION.M_SIN_SEG\n    AS RECODE POBLACION.S5_P7_6\n"
        "    (1 = 1)\n    (0 = 0)\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "TABLE T1 AS AREALIST OF DISTRITO, POBLACION.M_EDAD TOTAL\n"
        "TABLE T2 AS AREALIST OF DISTRITO, POBLACION.M_DNI TOTAL\n"
        "TABLE T3 AS AREALIST OF DISTRITO, POBLACION.M_SIS TOTAL\n"
        "TABLE T4 AS AREALIST OF DISTRITO, POBLACION.M_SIN_SEG TOTAL\n"
    )
    spc_p_edad = (
        f"RUNDEF Job\n{sel_block}\n"
        "DEFINE POBLACION.M_ALFAB\n    AS RECODE POBLACION.P14LEER\n"
        "    (1 = 0)\n    (2 = 1)\n    FOR POBLACION.S5_P3 >= 15\n"
        "    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "DEFINE POBLACION.M_SUP25\n    AS RECODE POBLACION.S5_P13\n"
        "    (7 = 1)\n    (9 - 13 = 1)\n    (1 - 6 = 0)\n    (8 = 0)\n"
        "    FOR POBLACION.S5_P3 >= 25\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "DEFINE POBLACION.M_ASIST\n    AS RECODE POBLACION.S5_P11\n"
        "    (1 = 1)\n    (2 = 0)\n    FOR POBLACION.S5_P3 >= 6 AND POBLACION.S5_P3 <= 16\n"
        "    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "DEFINE POBLACION.M_INDIG\n    AS RECODE POBLACION.S5_P10\n"
        "    (1 - 4 = 1)\n    (11 - 63 = 1)\n    (5 - 10 = 0)\n"
        "    FOR POBLACION.S5_P3 >= 12\n    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "DEFINE POBLACION.M_MIGR\n    AS RECODE POBLACION.S5_P5\n"
        "    (2 - 3 = 1)\n    (1 = 0)\n    FOR POBLACION.S5_P3 >= 5\n"
        "    RANGE 0 - 1\n    TYPE INTEGER\n\n"
        "TABLE T1 AS AREALIST OF DISTRITO, POBLACION.M_ALFAB TOTAL\n"
        "TABLE T2 AS AREALIST OF DISTRITO, POBLACION.M_SUP25 TOTAL\n"
        "TABLE T3 AS AREALIST OF DISTRITO, POBLACION.M_ASIST TOTAL\n"
        "TABLE T4 AS AREALIST OF DISTRITO, POBLACION.M_INDIG TOTAL\n"
        "TABLE T5 AS AREALIST OF DISTRITO, POBLACION.M_MIGR TOTAL\n"
    )
    return {
        "v_ocup_1": (
            spc_v_ocup_1,
            (
                "viv_agua_red_publica",
                "viv_agua_dentro_vivienda",
                "viv_electricidad_red_publica",
                "viv_paredes_ladrillo_cemento",
            ),
        ),
        "v_ocup_2": (spc_v_ocup_2, ("viv_piso_tierra", "viv_s2p8_grupos", "viv_hacinamiento")),
        "v_improv": (spc_v_improv, ("viv_improvisada_o_inadecuada",)),
        "h_ocup": (
            spc_h_ocup,
            (
                "hog_propia_con_titulo",
                "hog_alquilada",
                "hog_jefatura_femenina",
                "hog_combustible_solido_cocina",
                "hog_combustible_limpio_exclusivo",
                "hog_nbi4_inasistencia_escolar",
                "hog_computadora_o_tablet",
                "hog_internet",
            ),
        ),
        "p_simple": (
            spc_p_simple,
            ("pob_edad_grupos", "pob_con_dni", "pob_afiliada_sis", "pob_sin_seguro_salud"),
        ),
        "p_edad": (
            spc_p_edad,
            (
                "pob_analfabetismo_15mas",
                "pob_educacion_superior_25mas",
                "pob_asistencia_escolar_6a16",
                "pob_autoidentificacion_indigena",
                "pob_migrante_reciente_5anios",
            ),
        ),
    }


def append_metric_rows(
    records: list[dict[str, Any]],
    *,
    ubigeos: Sequence[str],
    metric_id: str,
    table: dict[str, dict[str, int]],
    den_override: dict[str, dict[str, int]] | None = None,
) -> None:
    """Agrega filas `(dataset_id, metric_id, ubigeo, num, den)` para un cuadro binario."""
    for ub in ubigeos:
        num, den = binary_num_den(table.get(ub))
        if den_override is not None:
            _, den = binary_num_den(den_override.get(ub))
        records.append(
            {
                "dataset_id": "censo_2025",
                "metric_id": metric_id,
                "ubigeo": ub,
                "num": num,
                "den": den,
            }
        )
