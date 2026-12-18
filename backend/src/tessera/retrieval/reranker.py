import asyncio
import platform
from dataclasses import dataclass, replace

import numpy as np
import onnxruntime as ort
from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer

from tessera.retrieval.keyword import Hit

# A cross-encoder reads every (question, chunk) pair in full, about 1 s per 10 full chunks on a
# 2-core CPU. So only the head of the fused list is rescored, and long chunks are cut.
CANDIDATES = 20
MAX_TOKENS = 256
BATCH_SIZE = 10


@dataclass(frozen=True)
class RerankerModel:
    repo: str
    # Pinned so an upstream re-upload can't silently change rankings.
    revision: str
    file: str


MODELS = {
    "large": RerankerModel(
        "onnx-community/bge-reranker-v2-m3-ONNX",
        "6f5ff65298512715a1e669753bc754d2bc8f367b",
        "onnx/model_int8.onnx",
    ),
    "small": RerankerModel(
        "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
        "1427fd652930e4ba29e8149678df786c240d8825",
        # Quantized per CPU family. The Oracle free tier runs ARM, laptops mostly x86.
        "onnx/model_qint8_arm64.onnx"
        if platform.machine().lower() in ("aarch64", "arm64")
        else "onnx/model_quint8_avx2.onnx",
    ),
}


class Reranker:
    """Cross-encoder that scores each (question, chunk) pair together, on the CPU."""

    def __init__(self, size: str = "large") -> None:
        model = MODELS[size]
        tokenizer = Tokenizer.from_file(
            hf_hub_download(model.repo, "tokenizer.json", revision=model.revision)
        )
        tokenizer.enable_truncation(MAX_TOKENS)
        tokenizer.enable_padding(pad_id=tokenizer.token_to_id("<pad>"), pad_token="<pad>")
        self._tokenizer = tokenizer
        self._session = ort.InferenceSession(
            hf_hub_download(model.repo, model.file, revision=model.revision),
            providers=["CPUExecutionProvider"],
        )

    async def rerank(self, query: str, hits: list[Hit]) -> list[Hit]:
        """Reorders the first CANDIDATES hits by relevance and keeps the rest after them.

        Never adds a hit, so whatever the ACL filter removed stays removed.
        """
        head, tail = hits[:CANDIDATES], hits[CANDIDATES:]
        if not head:
            return []
        scores = await asyncio.to_thread(self._score, query, [h.text for h in head])
        return order_by_score(head, scores) + tail

    def _score(self, query: str, texts: list[str]) -> list[float]:
        scores: list[float] = []
        for start in range(0, len(texts), BATCH_SIZE):
            encoded = self._tokenizer.encode_batch(
                [(query, text) for text in texts[start : start + BATCH_SIZE]]
            )
            logits = self._session.run(
                ["logits"],
                {
                    "input_ids": np.array([e.ids for e in encoded], dtype=np.int64),
                    "attention_mask": np.array([e.attention_mask for e in encoded], dtype=np.int64),
                },
            )[0]
            scores.extend(logits[:, 0].tolist())
        return scores


def order_by_score(hits: list[Hit], scores: list[float]) -> list[Hit]:
    # The incoming rank breaks ties, so the same query always returns the same order.
    order = sorted(range(len(hits)), key=lambda i: (-scores[i], i))
    return [replace(hits[i], score=scores[i]) for i in order]
