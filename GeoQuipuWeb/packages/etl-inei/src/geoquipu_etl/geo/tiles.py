"""Exportación FlatGeobuf y generación de tiles vectoriales PMTiles (`IMPL-01 §2.5`)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import geopandas as gpd
from pydantic import BaseModel, Field

TILE_LAYER_ZOOM_CONFIG: dict[str, tuple[int, int]] = {
    "departamento": (0, 7),
    "provincia": (4, 9),
    "distrito": (5, 12),
}

TILE_ATTRIBUTE_COLUMNS: tuple[str, ...] = (
    "geo_id",
    "parent_geo_id",
    "geo_level",
    "codigo",
    "ubigeo",
    "cod_dpto",
    "cod_prov",
    "nombre",
)


class TilesBuildResult(BaseModel):
    """Resultado verificable de `build-tiles` (FlatGeobuf + PMTiles)."""

    dataset_id: str
    layers: dict[str, int] = Field(default_factory=dict)
    fgb_paths: list[Path] = Field(default_factory=list)
    pmtiles_path: Path
    pmtiles_bytes: int


def export_flatgeobuf_layers(
    geoparquet_path: Path,
    fgb_dir: Path,
) -> tuple[dict[str, Path], dict[str, int]]:
    """Exporta capas limpias `departamento`, `provincia` y `distrito` en FlatGeobuf."""
    if not geoparquet_path.is_file():
        raise FileNotFoundError(f"No existe GeoParquet para generar tiles: {geoparquet_path}")

    gdf = gpd.read_parquet(geoparquet_path)
    if gdf.crs is None:
        gdf = gdf.set_crs("EPSG:4326")
    elif gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs("EPSG:4326")

    fgb_dir.mkdir(parents=True, exist_ok=True)
    attr_cols = [c for c in TILE_ATTRIBUTE_COLUMNS if c in gdf.columns]
    exported: dict[str, Path] = {}
    counts: dict[str, int] = {}

    for layer_name in ("distrito", "provincia", "departamento"):
        sub = gdf.loc[gdf["geo_level"] == layer_name, [*attr_cols, "geometry"]].copy()
        if sub.empty:
            continue
        sub_gdf = gpd.GeoDataFrame(sub, geometry="geometry", crs="EPSG:4326")
        out_fgb = fgb_dir / f"{layer_name}.fgb"
        sub_gdf.to_file(out_fgb, driver="FlatGeobuf")
        exported[layer_name] = out_fgb
        counts[layer_name] = len(sub_gdf)

    if not exported:
        raise ValueError(f"No hay capas vectoriales exportables en {geoparquet_path}")
    return exported, counts


def _run_tool_command(cmd: list[str], *, label: str, timeout_s: int) -> None:
    """Ejecuta `tippecanoe` / `tile-join` validando código de salida y captura de error."""
    proc = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"{label} falló (código {proc.returncode}): "
            f"{proc.stderr.strip() or proc.stdout.strip()}"
        )


def _tippecanoe_layer_cmd(
    tippecanoe_path: str,
    *,
    layer_name: str,
    fgb_path: Path,
    out_path: Path,
) -> list[str]:
    """Construye argumentos `tippecanoe` para compilar una sola capa."""
    minz, maxz = TILE_LAYER_ZOOM_CONFIG[layer_name]
    return [
        tippecanoe_path,
        "-o",
        str(out_path),
        "--force",
        "--quiet",
        "--detect-shared-borders",
        "--coalesce-densest-as-needed",
        f"-Z{minz}",
        f"-z{maxz}",
        "-l",
        layer_name,
        str(fgb_path),
    ]


def build_pmtiles_from_geoparquet(
    dataset_id: str,
    *,
    geoparquet_path: Path,
    fgb_dir: Path,
    pmtiles_path: Path,
    tippecanoe_bin: str = "tippecanoe",
    tile_join_bin: str = "tile-join",
    timeout_s: int = 600,
) -> TilesBuildResult:
    """Convierte `unidades_geograficas.geoparquet` → FlatGeobuf → `<dataset_id>.pmtiles`.

    Compila cada nivel por separado con `--detect-shared-borders` y los une con
    `tile-join` para evitar cruces combinatorios entre capas jerárquicas superpuestas.
    """
    resolved_bin = shutil.which(tippecanoe_bin)
    if resolved_bin is None:
        raise FileNotFoundError(
            f"No se encontró binario '{tippecanoe_bin}' en PATH. "
            "Ejecuta `build-tiles` dentro del contenedor ETL Linux (`geoquipu-etl:dev`)."
        )

    resolved_join: str | None = None
    if len(TILE_LAYER_ZOOM_CONFIG) > 1:
        resolved_join = shutil.which(tile_join_bin)

    fgb_map, counts = export_flatgeobuf_layers(geoparquet_path, fgb_dir)
    pmtiles_path.parent.mkdir(parents=True, exist_ok=True)
    if len(fgb_map) > 1 and resolved_join is None:
        raise FileNotFoundError(
            f"No se encontró binario '{tile_join_bin}' en PATH para unir capas PMTiles."
        )

    layers_tmp_dir = fgb_dir / "_layers"
    temp_layer_files: list[Path] = []
    try:
        layer_outputs: list[Path] = []
        for layer_name, fgb_path in fgb_map.items():
            if len(fgb_map) == 1:
                out_path = pmtiles_path
            else:
                layers_tmp_dir.mkdir(parents=True, exist_ok=True)
                out_path = layers_tmp_dir / f"{layer_name}.pmtiles"
                temp_layer_files.append(out_path)
            cmd = _tippecanoe_layer_cmd(
                resolved_bin,
                layer_name=layer_name,
                fgb_path=fgb_path,
                out_path=out_path,
            )
            _run_tool_command(cmd, label=f"tippecanoe ({layer_name})", timeout_s=timeout_s)
            layer_outputs.append(out_path)

        if len(layer_outputs) > 1:
            assert resolved_join is not None
            join_cmd = [
                resolved_join,
                "-f",
                "--no-tile-size-limit",
                "-o",
                str(pmtiles_path),
                *[str(p) for p in layer_outputs],
            ]
            _run_tool_command(join_cmd, label="tile-join", timeout_s=timeout_s)
    finally:
        for p in temp_layer_files:
            if p.exists():
                p.unlink()

    if not pmtiles_path.is_file():
        raise RuntimeError(f"No se generó archivo PMTiles esperado: {pmtiles_path}")

    header = pmtiles_path.read_bytes()[:7]
    if header != b"PMTiles":
        raise RuntimeError(
            f"Archivo PMTiles inválido en {pmtiles_path}: "
            f"cabecera={header!r} (se esperaba PMTiles)."
        )

    return TilesBuildResult(
        dataset_id=dataset_id,
        layers=counts,
        fgb_paths=list(fgb_map.values()),
        pmtiles_path=pmtiles_path,
        pmtiles_bytes=pmtiles_path.stat().st_size,
    )
