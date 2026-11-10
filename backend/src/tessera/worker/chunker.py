import hashlib
import re
from dataclasses import dataclass

# About 375 tokens. Long enough to hold a whole section, short enough that one chunk is about
# one thing, which keeps its embedding specific.
MAX_CHARS = 1500


@dataclass(frozen=True)
class Chunk:
    ord: int
    text: str
    span_hash: str


def chunk_text(text: str, max_chars: int = MAX_CHARS) -> list[Chunk]:
    """Split on blank lines, then pack whole paragraphs into chunks of up to `max_chars`."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text.replace("\r\n", "\n"))]
    pieces = [piece for p in paragraphs if p for piece in _split_long(p, max_chars)]
    packed: list[str] = []
    for piece in pieces:
        # Boundaries fall between paragraphs, so an edit inside one paragraph leaves the
        # chunks after it unchanged unless it moves a paragraph across a boundary.
        if packed and len(packed[-1]) + 2 + len(piece) <= max_chars:
            packed[-1] += "\n\n" + piece
        else:
            packed.append(piece)
    return [Chunk(i, t, hashlib.sha256(t.encode()).hexdigest()) for i, t in enumerate(packed)]


def _split_long(paragraph: str, max_chars: int) -> list[str]:
    if len(paragraph) <= max_chars:
        return [paragraph]
    parts: list[str] = []
    current = ""
    for word in paragraph.split():
        if current and len(current) + 1 + len(word) > max_chars:
            parts.append(current)
            current = word
        else:
            current = f"{current} {word}" if current else word
    parts.append(current)
    return parts
