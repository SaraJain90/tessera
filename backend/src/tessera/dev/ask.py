import asyncio
import logging
import sys
import time

import httpx

from tessera.answers.groq import MODELS_URL, stream_chat
from tessera.config import get_settings

log = logging.getLogger("tessera.ask")


async def models(api_key: str) -> None:
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get(MODELS_URL, headers={"Authorization": f"Bearer {api_key}"})
        r.raise_for_status()
    for m in sorted(r.json()["data"], key=lambda m: m["id"]):
        log.info("%-45s context %s", m["id"], m.get("context_window"))


async def ask(api_key: str, model: str, question: str) -> None:
    pieces: list[str] = []
    started = time.perf_counter()
    first: float | None = None
    async with httpx.AsyncClient(timeout=60) as client:
        async for text in stream_chat(
            client, api_key, model, [{"role": "user", "content": question}]
        ):
            first = first or time.perf_counter() - started
            pieces.append(text)
    total = time.perf_counter() - started
    log.info("%s\n", "".join(pieces))
    log.info(
        "%s: first token %.0f ms, done in %.0f ms", model, (first or total) * 1000, total * 1000
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = get_settings()
    if not settings.groq_api_key:
        raise SystemExit("set TESSERA_GROQ_API_KEY in backend/.env")
    api_key = settings.groq_api_key.get_secret_value()
    question = " ".join(sys.argv[1:])
    if not question:
        asyncio.run(models(api_key))
    elif not settings.groq_model:
        raise SystemExit("set TESSERA_GROQ_MODEL in backend/.env, `make ask` lists the models")
    else:
        asyncio.run(ask(api_key, settings.groq_model, question))


if __name__ == "__main__":
    main()
