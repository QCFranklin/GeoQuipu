"""Pruebas unitarias y de integración local para extracción y contratos ETL (`IMPL-01 §2.2`)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, cast

import numpy as np
import polars as pl
import pyreadstat
import pytest

from geoquipu_etl.cli import _find_redatam_dictionary, _run_extract, _run_transform
from geoquipu_etl.contracts import (
    CODIGOS_VARIABLES_SCHEMA,
    CONTROL_DISTRITOS_SCHEMA,
    PERSONAS_STAGING_SCHEMA,
    ContractValidationError,
    assert_code_columns_string,
    validate_contract,
)
from geoquipu_etl.extract import (
    build_codigos_variables_from_cats,
    build_codigos_variables_from_redatam_labels,
    classify_missing_category,
    extract_readstat_file,
    extract_redatam_binary_partitions,
    extract_redatam_csv_dir,
    fetch_censo_2025_cuadros,
    parse_redatam_table_html,
)
from geoquipu_etl.sources import load_control_distritos, load_control_totales, load_source_spec
from geoquipu_etl.transform import build_metric_aggregates_from_cuadros

REPO_WEB_ROOT = Path(__file__).resolve().parents[2]
REAL_RAW_2017_CATS = REPO_WEB_ROOT / "data" / "raw" / "censo_2017" / "cats_2017.json"
REAL_RAW_2025_CATS = REPO_WEB_ROOT / "data" / "raw" / "censo_2025" / "cats_2025.json"


def test_sources_and_control_preserve_string_ubigeo() -> None:
    spec_2017 = load_source_spec("censo_2017")
    spec_2025 = load_source_spec("censo_2025")
    spec_enaho = load_source_spec("enaho_referencia")

    assert spec_2017.canal == "redatam"
    assert spec_2025.canal == "redatam"
    assert spec_enaho.canal == "readstat"

    ctrl_all = load_control_distritos("censo_2017")
    assert ctrl_all.schema["ubigeo_inei"] == pl.String
    assert "010101" in ctrl_all["ubigeo_inei"].to_list()

    ctrl_moq = load_control_distritos("censo_2017", ccdd_filter="18")
    validated = validate_contract(ctrl_moq, CONTROL_DISTRITOS_SCHEMA, label="ctrl_moq_2017")
    assert validated.height == 20
    assert "180101" in validated["ubigeo_inei"].to_list()

    tot_2025 = load_control_totales("censo_2025")
    assert tot_2025.schema["codigo"] == pl.String
    assert "PER" in tot_2025["codigo"].to_list()
    assert "01" in tot_2025["codigo"].to_list()
    assert "18" in tot_2025["codigo"].to_list()


def test_classify_missing_category_avoids_false_positives() -> None:
    assert classify_missing_category("No sabe leer y escribir") is False
    assert classify_missing_category("Celular con aplicaciones") is False
    assert classify_missing_category("No aplica") is True
    assert classify_missing_category("Sin información / Omisión") is True
    assert classify_missing_category("No especificado") is True


def test_build_codigos_variables_from_cats_fixture(tmp_path: Path) -> None:
    cats_file = tmp_path / "cats_fixture.json"
    cats_file.write_text(
        """{
  "VIV": [
    {
      "nombre": "C2P1",
      "rotulo": "Tipo de vivienda",
      "grupo": "VIVIENDA",
      "rango": "1 - 9",
      "categorias": [["1", "Casa independiente"], ["9", "No especificado"]]
    }
  ],
  "POB": [
    {
      "nombre": "C5P12",
      "rotulo": "Sabe leer y escribir (Para personas de 3 y más años)",
      "grupo": "EDUCACION",
      "rango": "1 - 2",
      "categorias": [["1", "Sí sabe leer y escribir"], ["2", "No sabe leer y escribir"]]
    },
    {
      "nombre": "C5P41",
      "rotulo": "Edad en años cumplidos",
      "grupo": "DEMOGRAFIA",
      "rango": "0 - 115",
      "categorias": []
    }
  ]
}""",
        encoding="utf-8",
    )
    df = build_codigos_variables_from_cats("censo_2017", cats_file)
    validated = validate_contract(df, CODIGOS_VARIABLES_SCHEMA, label="cats_fixture")

    assert validated.height == 5
    no_sabe = validated.filter(
        (pl.col("nombre_variable") == "c5p12") & (pl.col("valor_codigo") == "2")
    )
    assert no_sabe["es_valor_perdido"].item() is False

    no_esp = validated.filter(
        (pl.col("nombre_variable") == "c2p1") & (pl.col("valor_codigo") == "9")
    )
    assert no_esp["es_valor_perdido"].item() is True

    edad = validated.filter(pl.col("nombre_variable") == "c5p41")
    assert edad["valor_codigo"].item() == "__continuo__"


@pytest.mark.skipif(
    not (REAL_RAW_2017_CATS.is_file() and REAL_RAW_2025_CATS.is_file()),
    reason="Archivos cats_*.json reales no presentes en data/raw/",
)
def test_build_codigos_variables_from_real_inei_cats() -> None:
    df_2017 = build_codigos_variables_from_cats("censo_2017", REAL_RAW_2017_CATS)
    df_2025 = build_codigos_variables_from_cats("censo_2025", REAL_RAW_2025_CATS)

    assert df_2017.height > 10_000
    assert df_2025.height > 8_000
    assert df_2017.filter(pl.col("etiqueta_categoria") == "No sabe leer y escribir")[
        "es_valor_perdido"
    ].to_list() == [False]
    assert df_2025.filter(
        pl.col("etiqueta_categoria") == "No ha utilizado: Celular con aplicaciones"
    )["es_valor_perdido"].to_list() == [False]
    assert df_2025.filter(
        pl.col("etiqueta_categoria") == "No aplica (de 0 a 2 años)"
    )["es_valor_perdido"].to_list() == [True]


def _write_redatam_csv_fixture(csv_dir: Path) -> None:
    csv_dir.mkdir(parents=True, exist_ok=True)
    labels_dir = csv_dir / "Labels"
    labels_dir.mkdir(parents=True, exist_ok=True)

    # cp1252 con tildes y códigos con cero a la izquierda (010101 y 180101)
    (csv_dir / "Departam.csv").write_bytes(
        "DEPARTAM_REF_ID;CCDD;NOMBDD\n1;01;Amazonas\n2;18;Moquegua\n".encode("cp1252")
    )
    (csv_dir / "Provinci.csv").write_bytes(
        "PROVINCI_REF_ID;DEPARTAM_REF_ID;CCPP;NOMBPP\n"
        "10;1;01;Chachapoyas\n"
        "20;2;01;Mariscal Nieto\n".encode("cp1252")
    )
    (csv_dir / "Distrito.csv").write_bytes(
        "DISTRITO_REF_ID;PROVINCI_REF_ID;CCDI;NOMBDI\n"
        "100;10;01;Chachapoyas\n"
        "200;20;01;Moquegua Año\n".encode("cp1252")
    )
    (csv_dir / "Vivienda.csv").write_bytes(
        "VIVIENDA_REF_ID;DISTRITO_REF_ID;C2P1\n1000;100;1\n2000;200;1\n".encode("cp1252")
    )
    (csv_dir / "Hogar.csv").write_bytes(
        "HOGAR_REF_ID;VIVIENDA_REF_ID;C3P1\n10000;1000;1\n20000;2000;2\n".encode("cp1252")
    )
    (csv_dir / "Poblacio.csv").write_bytes(
        "POBLACIO_REF_ID;HOGAR_REF_ID;C5P2;C5P41\n"
        "100001;10000;1;25\n"
        "200001;20000;2;34\n"
        "200002;20000;1;7\n".encode("cp1252")
    )

    (labels_dir / "POBLACIO-VARIABLES.csv").write_text(
        "variable;label\n"
        "C5P2;Sexo de la persona\n"
        "C5P41;Edad en años cumplidos\n",
        encoding="utf-8",
    )
    (labels_dir / "POBLACIO-C5P2-LABELS.csv").write_text(
        "C5P2;label\n1;Hombre\n2;Mujer\n",
        encoding="utf-8",
    )


def test_extract_redatam_csv_dir_hierarchy_and_ccdd_filter(tmp_path: Path) -> None:
    csv_dir = tmp_path / "redatam_csv"
    _write_redatam_csv_fixture(csv_dir)

    all_tables = extract_redatam_csv_dir(csv_dir, "censo_2017", encoding="cp1252")
    assert all_tables["personas"].schema["ubigeo"] == pl.String
    assert all_tables["personas"].schema["ccdd"] == pl.String
    assert "010101" in all_tables["personas"]["ubigeo"].to_list()
    assert "180101" in all_tables["personas"]["ubigeo"].to_list()

    moq_tables = extract_redatam_csv_dir(
        csv_dir, "censo_2017", encoding="cp1252", ccdd_filter="18"
    )
    assert moq_tables["viviendas"].height == 1
    assert moq_tables["hogares"].height == 1
    assert moq_tables["personas"].height == 2
    assert moq_tables["personas"]["ubigeo"].unique().to_list() == ["180101"]

    lbl_codigos = build_codigos_variables_from_redatam_labels("censo_2017", csv_dir / "Labels")
    assert lbl_codigos.height == 3
    assert set(lbl_codigos["nombre_variable"].to_list()) == {"c5p2", "c5p41"}


def test_extract_readstat_sav_chunked_preserves_zero_padded_codes(tmp_path: Path) -> None:
    sav_path = tmp_path / "enaho_personas_fixture.sav"
    raw_df = pl.DataFrame(
        {
            "UBIGEO": [10101, 180101, 180102],
            "CONGLOME": [12, 345, 345],
            "VIVIENDA": [1, 2, 3],
            "HOGAR": [1, 1, 2],
            "CODPERSO": [1, 1, 2],
            "P207": [1, 2, 1],
            "FACTOR07": [12.5, 8.2, 9.1],
        }
    )
    pyreadstat.write_sav(
        cast(Any, raw_df.to_pandas()),
        str(sav_path),
        column_labels={
            "UBIGEO": "Ubicación geográfica",
            "P207": "Sexo del informante",
            "FACTOR07": "Factor de expansión",
        },
        variable_value_labels={"P207": {1.0: "Hombre", 2.0: "Mujer"}},
    )

    df_moq, cod_df = extract_readstat_file(
        sav_path,
        dataset_id="enaho_referencia",
        tabla="personas",
        chunk_size=2,
        ccdd_filter="18",
        validate_microdata=False,
    )
    assert df_moq.height == 2
    assert df_moq.schema["ubigeo"] == pl.String
    assert df_moq.schema["conglome"] == pl.String
    assert df_moq["ubigeo"].to_list() == ["180101", "180102"]
    assert df_moq["conglome"].to_list() == ["000345", "000345"]
    assert df_moq["vivienda"].to_list() == ["002", "003"]
    assert df_moq["hogar"].to_list() == ["01", "02"]
    assert cod_df.filter(pl.col("nombre_variable") == "p207").height == 2


def test_contracts_reject_integer_codes_and_bad_ubigeo() -> None:
    bad_df = pl.DataFrame(
        {
            "ubigeo": [180101],
            "ccdd": [18],
            "id_vivienda": ["1"],
            "id_hogar": ["1"],
            "id_persona": ["1"],
        }
    )
    with pytest.raises(ContractValidationError):
        assert_code_columns_string(bad_df, ["ubigeo", "ccdd"])
    with pytest.raises(ContractValidationError):
        validate_contract(bad_df, PERSONAS_STAGING_SCHEMA, label="bad_personas")


def test_cli_run_extract_on_fixture_directory(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw" / "censo_2017"
    staging_dir = tmp_path / "staging" / "censo_2017"
    _write_redatam_csv_fixture(raw_dir / "csv")

    summary = _run_extract(
        "censo_2017",
        ccdd="18",
        raw_dir=raw_dir,
        staging_dir=staging_dir,
    )
    assert summary["control_distritos_rows"] == 20
    assert summary["codigos_variables_rows"] == 3
    assert summary["micro_viviendas_rows"] == 1
    assert summary["micro_hogares_rows"] == 1
    assert summary["micro_personas_rows"] == 2
    assert (staging_dir / "control_distritos.parquet").is_file()
    assert (staging_dir / "dict" / "codigos_variables.parquet").is_file()
    assert (staging_dir / "micro" / "personas.parquet").is_file()


def test_find_redatam_dictionary_nested_based_layout(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw" / "censo_2017"
    raw_dir.mkdir(parents=True)
    # Diccionario suelto sin .ptr/.rbf no debe elegirse
    (raw_dir / "PERU2017.dic").write_text("dummy", encoding="utf-8")
    nested = raw_dir / "BaseD" / "BaseR"
    nested.mkdir(parents=True)
    (nested / "CPVPER2017D.dicX").write_text("<redDictionary_XML/>", encoding="utf-8")
    (nested / "CPVPER2017D.dic").write_text("dic", encoding="utf-8")
    (nested / "CPVPER2017D-0000.ptr").write_bytes(b"ptr")

    found = _find_redatam_dictionary(raw_dir)
    assert found == nested / "CPVPER2017D.dic"


def _pack_redatam_pck(values: list[int], bits: int) -> bytes:
    """Empaqueta enteros sin signo en palabras `<u4` big-endian bit-stream como REDATAM."""
    total_bits = len(values) * bits
    n_words = max(1, (total_bits + 31) // 32)
    bit_buf = np.zeros(n_words * 32, dtype=np.uint8)
    for idx, val in enumerate(values):
        for b in range(bits):
            bit_buf[idx * bits + (bits - 1 - b)] = (val >> b) & 1
    be_bytes = np.packbits(bit_buf, bitorder="big").tobytes()
    be_words = np.frombuffer(be_bytes, dtype=">u4")
    return be_words.astype("<u4").tobytes()


def test_extract_redatam_binary_partitions_and_transform_pipeline(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw" / "censo_2017"
    base_r = raw_dir / "BaseD" / "BaseR"
    base_r.mkdir(parents=True)
    staging_dir = tmp_path / "staging" / "censo_2017"

    # Jerarquía: 1 dpto (18) -> 1 prov (01) -> 1 dist (01) -> 2 viv -> 2 hog -> 3 per
    np.array([0, 1], dtype="<u4").tofile(base_r / "dpto.ptr")
    np.array([0, 1], dtype="<u4").tofile(base_r / "prov.ptr")
    np.array([0, 1], dtype="<u4").tofile(base_r / "dist.ptr")
    np.array([0, 2], dtype="<u4").tofile(base_r / "viv.ptr")
    np.array([0, 1, 2], dtype="<u4").tofile(base_r / "hog.ptr")
    np.array([0, 2, 3], dtype="<u4").tofile(base_r / "per.ptr")

    (base_r / "ccdd.rbf").write_bytes(b"18")
    (base_r / "ccpp.rbf").write_bytes(b"01")
    (base_r / "ccdi.rbf").write_bytes(b"01")
    # Viviendas (2 filas): VAREA (2 bits: 1, 2), C2P6 agua (4 bits: 1, 15 -> notappl=null)
    (base_r / "varea.rbf").write_bytes(_pack_redatam_pck([1, 2], 2))
    (base_r / "c2p6.rbf").write_bytes(_pack_redatam_pck([1, 15], 4))
    # Hogares (2 filas): C4P1 cocina (3 bits: 1, 2)
    (base_r / "c4p1.rbf").write_bytes(_pack_redatam_pck([1, 2], 3))
    # Personas (3 filas): C5P2 sexo (2 bits), C5P41 edad (7 bits: 25, 10, 127 notappl->null),
    # C5P12 alfabeta (2 bits: 1, 3 missing->null, 2), FACTORPOND (<f8)
    (base_r / "c5p2.rbf").write_bytes(_pack_redatam_pck([1, 2, 1], 2))
    (base_r / "c5p41.rbf").write_bytes(_pack_redatam_pck([25, 10, 127], 7))
    (base_r / "c5p12.rbf").write_bytes(_pack_redatam_pck([1, 3, 2], 2))
    np.array([1.0, 1.0, 1.0], dtype="<f8").tofile(base_r / "factor.rbf")

    def _add_var(
        parent: ET.Element,
        name: str,
        filename: str,
        dtype: str,
        size: int,
        rmin: int | None = None,
        rmax: int | None = None,
        notappl: int | None = None,
        missing: int | None = None,
    ) -> None:
        v = ET.SubElement(parent, "variable")
        ET.SubElement(v, "name").text = name
        ET.SubElement(v, "filename").text = filename
        vdc = ET.SubElement(v, "varDicChoice")
        ET.SubElement(vdc, "datasetType").text = dtype
        ET.SubElement(vdc, "datasetSize").text = str(size)
        if rmin is not None or rmax is not None:
            rng = ET.SubElement(v, "range")
            if rmin is not None:
                ET.SubElement(rng, "rangeMin").text = str(rmin)
            if rmax is not None:
                ET.SubElement(rng, "rangeMax").text = str(rmax)
        if notappl is not None:
            ET.SubElement(v, "notappl").text = str(notappl)
        if missing is not None:
            ET.SubElement(v, "missing").text = str(missing)

    root_xml = ET.Element("redDictionary_XML")
    root_el = ET.SubElement(root_xml, "root")
    e_dpto = ET.SubElement(root_el, "entity")
    ET.SubElement(e_dpto, "name").text = "DEPARTAM"
    ET.SubElement(e_dpto, "filename").text = "dpto.ptr"
    _add_var(e_dpto, "CCDD", "ccdd.rbf", "CHR", 2)

    e_prov = ET.SubElement(e_dpto, "entity")
    ET.SubElement(e_prov, "name").text = "PROVINCI"
    ET.SubElement(e_prov, "filename").text = "prov.ptr"
    _add_var(e_prov, "CCPP", "ccpp.rbf", "CHR", 2)

    e_dist = ET.SubElement(e_prov, "entity")
    ET.SubElement(e_dist, "name").text = "DISTRITO"
    ET.SubElement(e_dist, "filename").text = "dist.ptr"
    _add_var(e_dist, "CCDI", "ccdi.rbf", "CHR", 2)

    e_viv = ET.SubElement(e_dist, "entity")
    ET.SubElement(e_viv, "name").text = "VIVIENDA"
    ET.SubElement(e_viv, "filename").text = "viv.ptr"
    _add_var(e_viv, "VAREA", "varea.rbf", "PCK", 2, 1, 2)
    _add_var(e_viv, "C2P6", "c2p6.rbf", "PCK", 4, 1, 8, notappl=15)

    e_hog = ET.SubElement(e_viv, "entity")
    ET.SubElement(e_hog, "name").text = "HOGAR"
    ET.SubElement(e_hog, "filename").text = "hog.ptr"
    _add_var(e_hog, "C4P1", "c4p1.rbf", "PCK", 3, 1, 6)

    e_per = ET.SubElement(e_hog, "entity")
    ET.SubElement(e_per, "name").text = "PERSONA"
    ET.SubElement(e_per, "filename").text = "per.ptr"
    _add_var(e_per, "C5P2", "c5p2.rbf", "PCK", 2, 1, 2)
    _add_var(e_per, "C5P41", "c5p41.rbf", "PCK", 7, 0, 120, notappl=127)
    _add_var(e_per, "C5P12", "c5p12.rbf", "PCK", 2, 1, 2, notappl=0, missing=3)
    _add_var(e_per, "FACTORPOND", "factor.rbf", "DBL", 64)

    dicx_path = base_r / "CPVPER2017D.dicX"
    dicx_path.write_text(ET.tostring(root_xml, encoding="unicode"), encoding="utf-8")

    res = extract_redatam_binary_partitions(
        dicx_path, staging_dir / "micro", dataset_id="censo_2017", ccdd_filter="18"
    )
    assert res["counts"] == {"viviendas": 2, "hogares": 2, "personas": 3}

    viv_df = pl.read_parquet(staging_dir / "micro" / "viviendas" / "ccdd=18" / "part-0000.parquet")
    per_df = pl.read_parquet(staging_dir / "micro" / "personas" / "ccdd=18" / "part-0000.parquet")
    assert viv_df.schema["ubigeo"] == pl.String
    assert viv_df["ubigeo"].to_list() == ["180101", "180101"]
    assert viv_df["c2p6"].to_list() == [1, None]
    assert per_df.schema["c5p41"] == pl.Int64
    assert per_df["c5p41"].to_list() == [25, 10, None]
    assert per_df["c5p12"].to_list() == [1, None, 2]

    ext_summary = _run_extract("censo_2017", ccdd="18", raw_dir=raw_dir, staging_dir=staging_dir)
    assert ext_summary["micro_personas_rows"] == 3
    tr_summary = _run_transform(
        "censo_2017", ccdd="18", staging_dir=staging_dir, strict_control=False
    )
    assert tr_summary["status"] == "ok"
    assert tr_summary["control_report"]["total_personas_actual"] == 3
    tr_per = pl.read_parquet(staging_dir / "micro" / "personas" / "ccdd=18" / "part-0000.parquet")
    assert tr_per["geo_id"].to_list() == ["dist:180101", "dist:180101", "dist:180101"]
    assert tr_per["d_es_alfabeta_15m"].to_list() == [True, None, None]


def test_parse_redatam_html_and_build_cuadros_aggregates(tmp_path: Path) -> None:
    cmdset_html = """
    <table>
      <tr>
        <td class="c2">C&oacute;digo</td>
        <td class="c3">0</td>
        <td class="c3">1</td>
        <td class="c3">Total</td>
      </tr>
      <tr>
        <td class="c1">180101</td>
        <td class="c4">35 505</td>
        <td class="c4">1 085</td>
        <td class="c4">36 590</td>
      </tr>
      <tr>
        <td class="c1">180102</td>
        <td class="c4">&nbsp;</td>
        <td class="c4">262</td>
        <td class="c4">262</td>
      </tr>
      <tr>
        <td class="c5">TOTAL</td>
        <td class="c6">35 505</td>
        <td class="c6">1 347</td>
        <td class="c6">36 852</td>
      </tr>
    </table>
    """
    parsed_cmd = parse_redatam_table_html(cmdset_html)
    assert parsed_cmd["180101"] == {"0": 35505, "1": 1085, "Total": 36590}
    assert parsed_cmd["180102"] == {"0": 0, "1": 262, "Total": 262}
    assert "TOTAL" not in parsed_cmd

    arealist_html = """
    <table>
      <tr>
        <td>&nbsp;</td><td>C&oacute;digo</td><td>Distrito:</td>
        <td>Hombre</td><td>Mujer</td>
      </tr>
      <tr>
        <td>&nbsp;</td><td>010101</td><td>Amazonas, Chachapoyas</td>
        <td>4 318</td><td>755</td>
      </tr>
    </table>
    """
    parsed_al = parse_redatam_table_html(arealist_html)
    assert parsed_al == {"010101": {"Hombre": 4318, "Mujer": 755}}

    ctrl_moq = load_control_distritos("censo_2025", ccdd_filter="18").sort("ubigeo_inei")
    ubigeos = ctrl_moq["ubigeo_inei"].to_list()

    class _FakeRedatamWebClient:
        def run_cmdset(self, spc: str) -> list[dict[str, dict[str, int]]]:
            n_tables = spc.count("TABLE ")
            if "POBLACION.M_EDAD" in spc:
                edad_tbl = {ub: {"1": 20, "2": 50, "3": 10, "4": 20} for ub in ubigeos}
                bin_tbl = {ub: {"0": 10, "1": 90, "Total": 100} for ub in ubigeos}
                return [edad_tbl] + [bin_tbl for _ in range(n_tables - 1)]
            if "POBLACION.S5_P2 TOTAL" in spc:
                val = 25 if "S5_P8_1 >= 3" in spc else 100
                return [{ub: {"Total": val} for ub in ubigeos}]
            return [
                {ub: {"0": 25, "1": 75, "Total": 100} for ub in ubigeos}
                for _ in range(n_tables)
            ]

        def run_arealist(
            self,
            *,
            item: str,
            variable: str,
            selection: str = "ALL",
            universe: str = "",
            text_filter: str = "",
        ) -> dict[str, dict[str, int]]:
            if variable == "VIVIENDA.S2_P7":
                return {
                    ub: {"Sí tiene servicio": 40, "No tiene servicio": 10} for ub in ubigeos
                }
            if "S5_P8_1 >= 3" in text_filter or (
                "S5_P16_1 = 1" in text_filter and "S5_P16_7" not in text_filter
            ):
                return {ub: {"Hombre": 10, "Mujer": 15} for ub in ubigeos}
            return {ub: {"Hombre": 50, "Mujer": 50} for ub in ubigeos}

    cuadros_dir = tmp_path / "raw" / "censo_2025" / "cuadros"
    res = fetch_censo_2025_cuadros(
        cuadros_dir, ccdd_filter="18", client=cast(Any, _FakeRedatamWebClient())
    )
    assert res["metrics"] == 30
    assert res["districts"] == ctrl_moq.height

    agg_out = build_metric_aggregates_from_cuadros(
        "censo_2025",
        cuadros_path=Path(res["path"]),
        control_distritos_df=ctrl_moq,
        agg_dir=tmp_path / "staging" / "censo_2025" / "agg",
    )
    assert agg_out is not None
    df_agg = pl.read_parquet(agg_out)
    assert df_agg["metric_id"].n_unique() == 30
    assert set(df_agg["source_mode"].unique().to_list()) == {"official_cuadros"}
    pais_lit = df_agg.filter(
        (pl.col("metric_id") == "pob_analfabetismo_15mas") & (pl.col("geo_level") == "pais")
    ).to_dicts()[0]
    assert pais_lit["num"] == pytest.approx(75.0 * ctrl_moq.height)
    assert pais_lit["den"] == pytest.approx(100.0 * ctrl_moq.height)
