import json
from collections.abc import AsyncIterator
from uuid import UUID

import httpx
import pytest

from tessera.answers import stream
from tessera.answers.groq import GroqError
from tessera.answers.prompt import NOT_FOUND, Source
from tessera.answers.stream import answer_events

ROSTER = Source(1, UUID(int=1), "Volunteer roster", "https://notion.so/roster", ["Meher and Kabir"])


def parse(events: list[str]) -> list[tuple[str, object]]:
    parsed = []
    for event in events:
        name, data = event.strip().split("\n")
        parsed.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return parsed


async def collect(sources: list[Source]) -> list[tuple[str, object]]:
    async with httpx.AsyncClient() as client:
        return parse([e async for e in answer_events(client, "key", "model", "who?", sources)])


async def test_sources_come_first_then_tokens_then_done(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_stream(*_: object) -> AsyncIterator[str]:
        for text in ["Meher and Kabir", " [1]"]:
            yield text

    monkeypatch.setattr(stream, "stream_chat", fake_stream)
    assert await collect([ROSTER]) == [
        (
            "sources",
            [{"number": 1, "title": "Volunteer roster", "url": "https://notion.so/roster"}],
        ),
        ("token", {"text": "Meher and Kabir"}),
        ("token", {"text": " [1]"}),
        ("done", {}),
    ]


async def test_no_sources_answers_without_calling_the_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    async def must_not_run(*_: object) -> AsyncIterator[str]:
        raise AssertionError("the LLM was called without sources")
        yield ""

    monkeypatch.setattr(stream, "stream_chat", must_not_run)
    assert await collect([]) == [("sources", []), ("token", {"text": NOT_FOUND}), ("done", {})]


async def test_rate_limit_ends_the_stream_with_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    async def busy(*_: object) -> AsyncIterator[str]:
        yield "Meher"
        raise GroqError("groq returned 429")

    monkeypatch.setattr(stream, "stream_chat", busy)
    events = await collect([ROSTER])
    assert [name for name, _ in events] == ["sources", "token", "error"]
