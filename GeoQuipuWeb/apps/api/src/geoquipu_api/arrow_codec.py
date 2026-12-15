"""Serialización Apache Arrow IPC por defecto con negociación JSON [SPEC-03 §2, ADR-08]."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from enum import Enum

import pyarrow as pa
import pyarrow.ipc as pa_ipc
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

ARROW_STREAM_MEDIA_TYPE = "application/vnd.apache.arrow.stream"


def _normalize_cell_value(value: object) -> object:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, list):
        return [v.value if isinstance(v, Enum) else str(v) for v in value]
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return value


def _to_row_dict(item: BaseModel | Mapping[str, object]) -> dict[str, object]:
    raw = item.model_dump(mode="json") if isinstance(item, BaseModel) else dict(item)
    return {str(k): _normalize_cell_value(v) for k, v in raw.items()}


def serialize_arrow_stream(
    rows: Sequence[BaseModel | Mapping[str, object]],
    *,
    envelope_metadata: Mapping[str, object] | None = None,
) -> bytes:
    """Serializa filas tabulares a un stream Apache Arrow IPC con metadatos en el esquema."""
    normalized = [_to_row_dict(r) for r in rows]
    if normalized:
        # Evita columnas con tipo `null` si toda la columna viene vacía en una muestra pequeña
        columns = list(normalized[0].keys())
        col_arrays: dict[str, pa.Array] = {}
        for col in columns:
            vals = [row.get(col) for row in normalized]
            if all(v is None for v in vals):
                col_arrays[col] = pa.array(vals, type=pa.string())
            else:
                col_arrays[col] = pa.array(vals)
        table = pa.table(col_arrays)
    else:
        table = pa.table({"geo_id": pa.array([], type=pa.string())})

    if envelope_metadata is not None:
        encoded_meta = json.dumps(
            dict(envelope_metadata),
            ensure_ascii=False,
            default=str,
        ).encode("utf-8")
        existing = table.schema.metadata or {}
        merged = {**existing, b"geoquipu:envelope": encoded_meta}
        table = table.replace_schema_metadata(merged)

    sink = pa.BufferOutputStream()
    with pa_ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table)
    return sink.getvalue().to_pybytes()


def wants_json(request: Request) -> bool:
    """Retorna True si el cliente solicita JSON explícitamente sin priorizar Arrow IPC."""
    accept = request.headers.get("accept", "").lower()
    if not accept or ("*/*" in accept and "application/json" not in accept):
        return False
    if ARROW_STREAM_MEDIA_TYPE in accept:
        return False
    return "application/json" in accept


def negotiate_analytical_response(
    request: Request,
    *,
    rows: Sequence[BaseModel | Mapping[str, object]],
    json_payload: BaseModel | Mapping[str, object],
    envelope_metadata: Mapping[str, object],
    status_code: int = 200,
) -> Response:
    """Devuelve Apache Arrow IPC por defecto o JSON si `Accept: application/json` [SPEC-03]."""
    if wants_json(request):
        content = (
            json_payload.model_dump(mode="json")
            if isinstance(json_payload, BaseModel)
            else dict(json_payload)
        )
        return JSONResponse(status_code=status_code, content=content)

    arrow_bytes = serialize_arrow_stream(rows, envelope_metadata=envelope_metadata)
    return Response(
        content=arrow_bytes,
        status_code=status_code,
        media_type=ARROW_STREAM_MEDIA_TYPE,
        headers={"X-GeoQuipu-Format": "arrow-stream"},
    )
