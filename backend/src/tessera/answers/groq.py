import json
from collections.abc import AsyncIterator

import httpx

CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
MODELS_URL = "https://api.groq.com/openai/v1/models"


class GroqError(Exception):
    pass


def delta_text(line: str) -> str | None:
    """The text in one streamed `data:` line, or None for lines that carry none."""
    if not line.startswith("data: "):
        return None
    payload = line.removeprefix("data: ")
    if payload == "[DONE]":
        return None
    choices = json.loads(payload).get("choices") or [{}]
    return choices[0].get("delta", {}).get("content") or None


async def stream_chat(
    client: httpx.AsyncClient, api_key: str, model: str, messages: list[dict[str, str]]
) -> AsyncIterator[str]:
    """Yield the reply's text pieces as Groq generates them."""
    async with client.stream(
        "POST",
        CHAT_URL,
        headers={"Authorization": f"Bearer {api_key}"},
        # Answers restate the sources, so any sampling randomness only adds slips: at 0.1 one
        # answer wrote "Aditis" for "Aditi".
        json={"model": model, "messages": messages, "stream": True, "temperature": 0},
    ) as r:
        if r.is_error:
            await r.aread()
            raise GroqError(f"groq returned {r.status_code}: {r.text[:200]}")
        async for line in r.aiter_lines():
            if text := delta_text(line):
                yield text
