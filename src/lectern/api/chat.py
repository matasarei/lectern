"""POST /api/chat: a streamed reply from the main model, with timing.

The M0 chat has no history or projects: it proves the runtime. It streams the runner's
OpenAI-style chunks as `{"type": "delta", "text": ...}` events and ends with
`{"type": "done", "ttft": seconds, "tps": tokens per second, "tokens": n}`.

For a child's account the messages end their system part with CHILD_RULES
(lectern.agent.prompts): the caller's own system messages first, joined into one, since a
chat template takes only one, at the start.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator

import httpx2
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from lectern.agent.context import TooLong, hold_request
from lectern.agent.loop import _stream_error
from lectern.agent.prompts import child_rules
from lectern.api.projects import CurrentUser
from lectern.api.sse import encode
from lectern.core.auth import User
from lectern.downloads.fetch import DownloadError
from lectern.runners.base import RunnerError
from lectern.runtime.supervisor import NotAvailable, Priority

router = APIRouter()


class Message(BaseModel):
    role: str = Field(pattern="^(system|user|assistant)$")
    content: str


class ChatRequest(BaseModel):
    messages: list[Message] = Field(min_length=1)
    max_tokens: int = Field(default=512, ge=1, le=8192)
    temperature: float = Field(default=0.6, ge=0, le=2)
    thinking: bool = False


def _messages(req: ChatRequest, user: User) -> list[dict]:
    """The messages as sent; for a child's account, with one system message first that ends
    with the child's rules, whatever system messages the caller sent and wherever."""
    messages = [m.model_dump() for m in req.messages]
    rules = child_rules(user)
    if not rules:
        return messages
    theirs = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    system = {"role": "system", "content": (theirs + rules).lstrip()}
    return [system, *(m for m in messages if m["role"] != "system")]


def _body(req: ChatRequest, user: User) -> dict:
    return {
        "messages": _messages(req, user),
        "max_tokens": req.max_tokens,
        "temperature": req.temperature,
        "stream": True,
        "stream_options": {"include_usage": True},
        "chat_template_kwargs": {"enable_thinking": req.thinking},
    }


@router.post("/chat")
async def chat(req: ChatRequest, request: Request, user: CurrentUser) -> StreamingResponse:
    runtime = request.app.state.runtime

    async def stream() -> AsyncIterator[bytes]:
        started = time.perf_counter()
        first: float | None = None
        tokens = 0
        server_tps: float | None = None
        try:
            async with runtime.lease("main", Priority.CHAT) as lease:
                yield encode({"type": "model", "model_id": lease.model_id, "ctx": lease.plan.ctx})
                body = _body(req, user)
                async with (
                    hold_request(runtime, lease, body["messages"], req.max_tokens),
                    lease.client.stream("POST", "/v1/chat/completions", json=body) as response,
                ):
                    if response.status_code != 200:
                        detail = (await response.aread()).decode(errors="replace")[:500]
                        yield encode({"type": "error", "detail": f"Model error: {detail}"})
                        return
                    async for line in response.aiter_lines():
                        if not line.startswith("data: ") or line == "data: [DONE]":
                            continue
                        try:
                            chunk = json.loads(line.removeprefix("data: "))
                        except json.JSONDecodeError:
                            yield encode(
                                {
                                    "type": "error",
                                    "detail": "The model server sent a malformed reply.",
                                }
                            )
                            return
                        if chunk.get("error"):  # failed after the 200, as the project chat says
                            detail = _stream_error(chunk["error"])
                            yield encode({"type": "error", "detail": f"Model error: {detail}"})
                            return
                        timings = chunk.get("timings") or {}
                        if timings.get("predicted_per_second"):
                            server_tps = float(timings["predicted_per_second"])
                        usage = chunk.get("usage") or {}
                        if usage.get("completion_tokens"):
                            tokens = int(usage["completion_tokens"])
                        for choice in chunk.get("choices") or []:
                            text = (choice.get("delta") or {}).get("content")
                            if text:
                                if first is None:
                                    first = time.perf_counter()
                                yield encode({"type": "delta", "text": text})
        except NotAvailable as exc:
            yield encode({"type": "error", "detail": str(exc)})
            return
        except TooLong as exc:
            yield encode(
                {"type": "error", "detail": f"The messages are too long for the model: {exc}."}
            )
            return
        except (RunnerError, DownloadError) as exc:
            # The model couldn't start, or its llama.cpp build couldn't be installed.
            yield encode({"type": "error", "detail": str(exc).splitlines()[0]})
            return
        except httpx2.HTTPError as exc:
            yield encode({"type": "error", "detail": f"Lost the model server: {exc}"})
            return
        ended = time.perf_counter()
        own_tps = tokens / (ended - first) if first and tokens and ended > first else None
        yield encode(
            {
                "type": "done",
                "ttft": round(first - started, 3) if first else None,
                "tps": round(server_tps or own_tps or 0.0, 1),
                "tokens": tokens,
            }
        )

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"}
    )
