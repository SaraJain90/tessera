import time
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

import httpx

from tessera.connectors.base import SourceDocument, SourcePrincipal

TOKEN_URL = "https://oauth2.googleapis.com/token"
FILES_URL = "https://www.googleapis.com/drive/v3/files"
GOOGLE_DOC = "application/vnd.google-apps.document"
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

    async def crawl(self) -> AsyncIterator[SourceDocument]:
        """Every Google Doc the connected account can open. Other file types are not indexed."""
        params = {
            "q": f"mimeType='{GOOGLE_DOC}' and trashed=false",
            "fields": f"nextPageToken,files({FILE_FIELDS})",
            "pageSize": "100",
        }
        while True:
            page = await self._get_json(FILES_URL, params)
            for f in page.get("files", []):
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
