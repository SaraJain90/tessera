import json

import httpx
import pytest

from tessera.answers.groq import GroqError, delta_text, stream_chat


def chunk(text: str) -> str:
    return "data: " + json.dumps({"choices": [{"delta": {"content": text}}]})


def test_text_is_read_from_a_streamed_line() -> None:
    assert delta_text(chunk("Meher")) == "Meher"


@pytest.mark.parametrize(
    "line",
    ["", ": keep-alive", "data: [DONE]", 'data: {"choices": [{"delta": {"role": "assistant"}}]}'],
)
def test_lines_without_text_yield_nothing(line: str) -> None:
    assert delta_text(line) is None


async def _stream(response: httpx.Response) -> list[str]:
    transport = httpx.MockTransport(lambda _: response)
    async with httpx.AsyncClient(transport=transport) as client:
        return [p async for p in stream_chat(client, "key", "model", [])]


async def test_stream_yields_pieces_in_order() -> None:
    body = "\n\n".join([chunk("Meher "), chunk("and Kabir"), "data: [DONE]"]) + "\n\n"
    assert await _stream(httpx.Response(200, text=body)) == ["Meher ", "and Kabir"]


async def test_rate_limit_is_raised_with_its_status() -> None:
    with pytest.raises(GroqError, match="429"):
        await _stream(httpx.Response(429, text='{"error": {"message": "rate limit"}}'))
