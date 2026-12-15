"""Router SSE del asistente QuipuBot (`POST /api/v1/chat/stream`) [SPEC-03 §4]."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from geoquipu_api.agent.stream import ChatStreamRequest, stream_quipubot_events
from geoquipu_api.deps import AppContainer, get_container

router = APIRouter(prefix="/chat", tags=["QuipuBot"])


@router.post("/stream")
async def chat_stream_endpoint(
    payload: ChatStreamRequest,
    request: Request,
    container: Annotated[AppContainer, Depends(get_container)],
) -> StreamingResponse:
    """Ejecuta un turno conversacional de QuipuBot y devuelve eventos SSE."""
    model_override = getattr(request.app.state, "quipubot_model_override", None)
    return StreamingResponse(
        stream_quipubot_events(container, payload, model_override=model_override),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
