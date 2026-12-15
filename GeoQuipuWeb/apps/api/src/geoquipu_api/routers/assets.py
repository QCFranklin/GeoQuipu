"""Router de lectura con soporte HTTP Range para PMTiles, GeoArrow y Parquet web."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from geoquipu_api.deps import AppContainer, get_container

router = APIRouter(prefix="/assets", tags=["Activos Cartográficos"])

_PMTILES_NAME_RE = re.compile(r"^[a-zA-Z0-9_.-]+\.pmtiles$")
_WEB_ASSET_NAME_RE = re.compile(r"^[a-zA-Z0-9_.-]+\.(parquet|geoarrow)$")


def _resolve_safe_asset(base_dir: Path, filename: str, pattern: re.Pattern[str]) -> Path:
    if ".." in filename or not pattern.match(filename):
        raise HTTPException(status_code=404, detail="Archivo cartográfico o tabular inválido.")
    root = base_dir.resolve()
    target = (root / filename).resolve()
    if root not in target.parents or not target.is_file():
        raise HTTPException(status_code=404, detail=f"Activo no encontrado: `{filename}`.")
    return target


@router.get("/tiles/{filename}")
def get_pmtiles_asset(
    filename: str,
    container: Annotated[AppContainer, Depends(get_container)],
) -> FileResponse:
    """Sirve archivos `.pmtiles` del release activo con soporte nativo HTTP Range (206)."""
    target = _resolve_safe_asset(container.release_dir / "tiles", filename, _PMTILES_NAME_RE)
    return FileResponse(
        path=target,
        media_type="application/octet-stream",
        headers={"Accept-Ranges": "bytes", "Cache-Control": "public, max-age=3600"},
    )


@router.get("/web/{filename}")
def get_web_table_asset(
    filename: str,
    container: Annotated[AppContainer, Depends(get_container)],
) -> FileResponse:
    """Sirve artefactos ligeros `.parquet` / `.geoarrow` para DuckDB-Wasm y deck.gl."""
    target = _resolve_safe_asset(container.release_dir / "web", filename, _WEB_ASSET_NAME_RE)
    media = (
        "application/vnd.apache.arrow.file"
        if target.suffix == ".geoarrow"
        else "application/vnd.apache.parquet"
    )
    return FileResponse(
        path=target,
        media_type=media,
        headers={"Accept-Ranges": "bytes", "Cache-Control": "public, max-age=3600"},
    )
