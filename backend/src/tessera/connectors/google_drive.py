import time
from collections.abc import AsyncIterator, Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx

from tessera.connectors.base import SourceDocument, SourcePrincipal

TOKEN_URL = "https://oauth2.googleapis.com/token"
FILES_URL = "https://www.googleapis.com/drive/v3/files"
GOOGLE_DOC = "application/vnd.google-apps.document"
FOLDER = "application/vnd.google-apps.folder"
FILE_FIELDS = (
    "id,name,webViewLink,modifiedTime,parents,"
    "permissions(type,emailAddress,domain,allowFileDiscovery,deleted)"
)


def principals_from_permissions(permissions: list[dict[str, Any]]) -> tuple[SourcePrincipal, ...]:
    found: list[SourcePrincipal] = []
    for p in permissions:
        if p.get("deleted"):
            continue
        kind = p.get("type")
        if kind in ("user", "group") and p.get("emailAddress"):
            found.append(SourcePrincipal(kind, p["emailAddress"].lower()))
        elif kind == "domain" and p.get("domain"):
            found.append(SourcePrincipal("domain", p["domain"].lower()))
        elif kind == "anyone":
            # Having the link is not an invitation to find the doc (docs/decisions/0005).
            found.append(SourcePrincipal("anyone" if p.get("allowFileDiscovery") else "link"))
    return tuple(found)


@dataclass(frozen=True)
class DriveFolder:
    folder_id: str
    name: str
    parent_ids: tuple[str, ...] = ()


def folders_within(chosen: Collection[str], folders: Mapping[str, Collection[str]]) -> set[str]:
    """The chosen folders plus every folder inside them, at any depth.

    folders maps each folder id to its parent ids. A folder can have several parents, and Drive
    can in rare cases report a cycle, so this walks down from the chosen ones and stops at
    folders it has already seen.
    """
    children: dict[str, list[str]] = {}
    for folder_id, parents in folders.items():
        for parent in parents:
            children.setdefault(parent, []).append(folder_id)
    found: set[str] = set()
    todo = list(chosen)
    while todo:
        folder_id = todo.pop()
        if folder_id in found:
            continue
        found.add(folder_id)
        todo.extend(children.get(folder_id, ()))
    return found


class GoogleDrive:
    source = "google"

    def __init__(
        self, client: httpx.AsyncClient, client_id: str, client_secret: str, refresh_token: str
    ) -> None:
        self._client = client
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._access_token: str | None = None
        self._expires_at = 0.0
        # None: the whole Drive. Otherwise only docs directly inside one of these folders. The
        # caller passes the chosen folders already expanded with folders_within.
        self.only_in: set[str] | None = None
        # At most this many docs per crawl, newest first. None: no limit.
        self.limit: int | None = None
        self.capped = False

    @property
    def notices(self) -> list[str]:
        """For the admin page, after a crawl."""
        if not self.capped:
            return []
        return [
            f"This Drive has more than {self.limit} Google Docs. Tessera reads the {self.limit} "
            "most recently changed. Choose folders to pick which ones."
        ]

    async def list_folders(self) -> list[DriveFolder]:
        """Every folder the connected account can see, owned or shared with it."""
        params = {
            "q": f"mimeType='{FOLDER}' and trashed=false",
            "fields": "nextPageToken,files(id,name,parents)",
            "pageSize": "1000",
        }
        found: list[DriveFolder] = []
        while True:
            page = await self._get_json(FILES_URL, params)
            found.extend(
                DriveFolder(f["id"], f["name"], tuple(f.get("parents", ())))
                for f in page.get("files", [])
            )
            if "nextPageToken" not in page:
                return found
            params["pageToken"] = page["nextPageToken"]

    async def crawl(self) -> AsyncIterator[SourceDocument]:
        """Every Google Doc the account can open, or only those in self.only_in.

        Other file types are not indexed. A doc outside the chosen folders is skipped before its
        text is downloaded, and the full crawl then marks it deleted if it was indexed before.
        """
        params = {
            "q": f"mimeType='{GOOGLE_DOC}' and trashed=false",
            "fields": f"nextPageToken,files({FILE_FIELDS})",
            "pageSize": "100",
            # Newest first, so a limit keeps the docs people are working on now.
            "orderBy": "modifiedTime desc",
        }
        self.capped = False
        read = 0
        while True:
            page = await self._get_json(FILES_URL, params)
            for f in page.get("files", []):
                if self.only_in is not None and not self.only_in.intersection(f.get("parents", ())):
                    continue
                if self.limit is not None and read >= self.limit:
                    # One more doc than the limit: stop here and say so.
                    self.capped = True
                    return
                read += 1
                yield SourceDocument(
                    source="google",
                    external_id=f["id"],
                    title=f["name"],
                    url=f.get("webViewLink"),
                    text=await self._export_text(f["id"]),
                    updated_at=datetime.fromisoformat(f["modifiedTime"]),
                    parent_ids=tuple(f.get("parents", ())),
                    # Drive omits permissions when the account cannot share the file. The doc
                    # then gets no principals and nobody sees it.
                    acl=principals_from_permissions(f.get("permissions", [])),
                )
            if "nextPageToken" not in page:
                return
            params["pageToken"] = page["nextPageToken"]

    async def _export_text(self, file_id: str) -> str:
        r = await self._client.get(
            f"{FILES_URL}/{file_id}/export",
            params={"mimeType": "text/plain"},
            headers=await self._auth_header(),
        )
        r.raise_for_status()
        # Plain-text exports start with a byte order mark.
        return r.text.removeprefix("﻿")

    async def _get_json(self, url: str, params: dict[str, str]) -> dict[str, Any]:
        r = await self._client.get(url, params=params, headers=await self._auth_header())
        r.raise_for_status()
        return r.json()

    async def _auth_header(self) -> dict[str, str]:
        if self._access_token is None or time.monotonic() >= self._expires_at:
            r = await self._client.post(
                TOKEN_URL,
                data={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "refresh_token": self._refresh_token,
                    "grant_type": "refresh_token",
                },
            )
            r.raise_for_status()
            token = r.json()
            self._access_token = token["access_token"]
            # A minute early, so a long crawl never sends a token that expires in flight.
            self._expires_at = time.monotonic() + token["expires_in"] - 60
        return {"Authorization": f"Bearer {self._access_token}"}
