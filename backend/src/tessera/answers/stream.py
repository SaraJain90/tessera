import json
import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx

from tessera.answers.groq import GroqError, stream_chat
from tessera.answers.prompt import NOT_FOUND, Source, build_messages

log = logging.getLogger("tessera.answers")


def sse(event: str, data: Any) -> str:
    """One Server-Sent Event."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def answer_events(
    client: httpx.AsyncClient, api_key: str, model: str, question: str, sources: list[Source]
) -> AsyncIterator[str]:
    """Sources first, so the UI can draw citation chips, then the answer as it arrives."""
    yield sse(
        "sources",
        [{"number": s.number, "title": s.title, "url": s.url} for s in sources],
    )
    if not sources:
        # Nothing the user can open matched, so there is nothing to send the LLM.
        yield sse("token", {"text": NOT_FOUND})
        yield sse("done", {})
        return
    try:
        async for text in stream_chat(client, api_key, model, build_messages(question, sources)):
            yield sse("token", {"text": text})
    except (GroqError, httpx.HTTPError) as exc:
        log.warning("answer failed: %s", exc)
        yield sse("error", {"message": "The answer service is busy. Try again in a minute."})
        return
    yield sse("done", {})
