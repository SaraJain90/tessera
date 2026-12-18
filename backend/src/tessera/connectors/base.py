from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

Source = Literal["google", "notion", "slack", "github"]


@dataclass(frozen=True)
class SourcePrincipal:
    """A grant as the source states it, before mapping to Tessera principals."""

    # "link" is kept apart from "anyone": it grants nothing unless the tenant opted in
    # (docs/decisions/0005), and only the mapping step knows the tenant's setting.
    kind: Literal["user", "group", "domain", "anyone", "link"]
    value: str = ""
    inherited_from: str | None = None


@dataclass(frozen=True)
class SourceDocument:
    source: Source
    external_id: str
    title: str
    url: str | None
    text: str
    updated_at: datetime | None
    parent_ids: tuple[str, ...] = ()
    acl: tuple[SourcePrincipal, ...] = ()


@dataclass(frozen=True)
class SourceChange:
    kind: Literal["content", "acl", "delete", "membership"]
    external_id: str


@dataclass(frozen=True)
class ChangePage:
    changes: list[SourceChange]
    next_cursor: str


class Crawler(Protocol):
    source: Source

    def crawl(self) -> AsyncIterator[SourceDocument]: ...


class Connector(Crawler, Protocol):
    async def fetch(self, external_id: str) -> SourceDocument | None:
        """None if the document was deleted or is no longer visible."""
        ...

    async def changes_since(self, cursor: str | None) -> ChangePage: ...

    async def can_read(self, external_id: str, user_token: str) -> bool:
        """Ask the source with the user's own OAuth token. False on any error or timeout."""
        ...
