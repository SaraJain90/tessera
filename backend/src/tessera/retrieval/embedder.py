import asyncio

import numpy as np
import onnxruntime as ort
from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer

MODEL_REPO = "Xenova/bge-m3"
# Pinned so an upstream re-upload can never silently change every stored vector.
MODEL_REVISION = "4de13258303883538bd53b696b452bf8099f0858"
MODEL_FILE = "onnx/model_int8.onnx"
DIMENSIONS = 1024
# Covers a 1500-character chunk even in token-heavy text. BGE-M3 allows 8192, but cost grows
# with the square of the length.
MAX_TOKENS = 1024
BATCH_SIZE = 16


class Embedder:
    """BGE-M3 dense embeddings on the CPU, int8 ONNX (docs/plan.md)."""

    def __init__(self) -> None:
        tokenizer = Tokenizer.from_file(
            hf_hub_download(MODEL_REPO, "tokenizer.json", revision=MODEL_REVISION)
        )
        tokenizer.enable_truncation(MAX_TOKENS)
        tokenizer.enable_padding(pad_id=tokenizer.token_to_id("<pad>"), pad_token="<pad>")
        self._tokenizer = tokenizer
        self._session = ort.InferenceSession(
            hf_hub_download(MODEL_REPO, MODEL_FILE, revision=MODEL_REVISION),
            providers=["CPUExecutionProvider"],
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        # Inference is CPU-bound, so it runs on a thread to keep the event loop free.
        return await asyncio.to_thread(self._embed, texts)

    def _embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH_SIZE):
            encoded = self._tokenizer.encode_batch(texts[start : start + BATCH_SIZE])
            hidden = self._session.run(
                ["last_hidden_state"],
                {
                    "input_ids": np.array([e.ids for e in encoded], dtype=np.int64),
                    "attention_mask": np.array([e.attention_mask for e in encoded], dtype=np.int64),
                },
            )[0]
            # BGE-M3's dense vector is the [CLS] token, normalized so cosine equals dot product.
            cls = hidden[:, 0]
            vectors.extend((cls / np.linalg.norm(cls, axis=1, keepdims=True)).tolist())
        return vectors


def vector_literal(values: list[float]) -> str:
    """pgvector's text format, so psycopg needs no vector adapter."""
    return "[" + ",".join(map(str, values)) + "]"
