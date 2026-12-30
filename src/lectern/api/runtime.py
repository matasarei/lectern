"""The Model Runtime over HTTP: what's loaded, live events, and unloading idle models."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.requests import HTTPConnection

from lectern.api.sse import hub_stream
from lectern.api.ws import hub_socket
from lectern.core import settings
from lectern.core.auth import require_admin
from lectern.runtime.supervisor import ModelRuntime

router = APIRouter()


def _runtime(request: HTTPConnection) -> ModelRuntime:
    return request.app.state.runtime


@router.get("/runtime")
async def get_runtime(request: Request) -> dict:
    # `async` on purpose: the runtime's state belongs to the event loop. A plain `def` would
    # run in a worker thread and could read it mid-change.
    runtime = _runtime(request)
    return {**runtime.state(), "tier": runtime.tier.value}


@router.get("/runtime/events")
async def runtime_events(request: Request) -> StreamingResponse:
    runtime = _runtime(request)
    return hub_stream(request, runtime.events, snapshot={"type": "state", **runtime.state()})


@router.websocket("/runtime/events")
async def runtime_events_socket(websocket: WebSocket) -> None:
    """The same events for the page, which follows them on a socket (see `lectern.api.ws`)."""
    runtime = _runtime(websocket)
    await hub_socket(websocket, runtime.events, snapshot={"type": "state", **runtime.state()})


class Unload(BaseModel):
    role: str | None = None


@router.post("/runtime/unload", dependencies=[Depends(require_admin)])
async def unload(body: Unload, request: Request) -> dict:
    return {"unloaded": await _runtime(request).unload_idle(body.role)}


# --- settings ------------------------------------------------------------------------------

# Only these values are implemented in M0; the others are shown in the UI as "later".
IMPLEMENTED = {
    "when_models_dont_fit": {"swap_between_phases"},
    "chat_during_job": {"pause_job_after_current_item"},
}


class RuntimeSettings(BaseModel):
    when_models_dont_fit: Literal["swap_between_phases", "keep_one_loaded"]
    chat_during_job: Literal["pause_job_after_current_item", "chat_waits"]


@router.get("/runtime/settings")
def get_settings(request: Request) -> dict:
    values = settings.get(
        request.app.state.sessions, settings.RUNTIME_KEY, settings.RUNTIME_DEFAULTS
    )
    return {
        "values": values,
        "implemented": {k: sorted(v) for k, v in IMPLEMENTED.items()},
    }


@router.put("/runtime/settings", dependencies=[Depends(require_admin)])
async def put_settings(body: RuntimeSettings, request: Request) -> dict:
    for key, allowed in IMPLEMENTED.items():
        if getattr(body, key) not in allowed:
            raise HTTPException(409, f"{getattr(body, key)!r} for {key} isn't available yet.")
    sessions = request.app.state.sessions
    await run_in_threadpool(settings.put, sessions, settings.RUNTIME_KEY, body.model_dump())
    return await run_in_threadpool(get_settings, request)
