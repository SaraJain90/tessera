# 0006: Notion content from an admin's connection, access from each member's Notion MCP token

**Status:** accepted, 2026-11-13, after the leak check passed. Deferred on 2026-11-12 in favour
of Discord, resumed the next day because Notion is a source communities rely on.

## Context

Drive returns each file's sharing list, so the crawl can map grants to principals. Notion's API
has no endpoint that lists who can open a page, so Tessera cannot read Notion permissions the
same way.

Other search products hit the same wall. Glean's Notion docs say it cannot respect Notion page
permissions, so every page shared with its connection is visible to all its users. Onyx says the
same, and its pull request to check results against each user's Notion MCP access was closed
unmerged (onyx-dot-app/onyx#15779). Dust skips Notion permissions and uses its own spaces.

So the only way to learn whether a person can open a page is to try opening it as them.

## Options

| Option | How access is decided | Problem |
| --- | --- | --- |
| A. Public connection (OAuth) per member | Pages each member picked | The picker lists only pages where the member has full access. View-only pages are missing |
| B. Personal access token per member | Pages each token can open | On the Free plan only owners can create one. Notion says not to use them for a product many people use |
| C. One internal connection alone | Everyone sees everything shared with it | A leak by design |
| D. Admin's connection for content, Notion MCP per member for access | Pages each member's MCP token can fetch | One fetch per member per page on the first sweep |

## Evidence, 2026-11-12

Test workspace: Aditi's Space, Free plan, Aditi as owner, Rahul as member. Notion MCP tested with
MCP Inspector against `https://mcp.notion.com/mcp`, signed in as Rahul (`notion-get-self`).

| Check | Result |
| --- | --- |
| Rahul as a guest connects with A | Refused: "As a guest, you can't install this connection" |
| Page shared with Rahul as "Can view", in A's picker | Not listed |
| Same page, MCP `notion-fetch` as Rahul | Returns its content |
| Aditi removes Rahul from the page, MCP `notion-fetch` again | 404 `object_not_found` about 10 s later |
| Page private to Aditi, MCP `notion-fetch` as Rahul (2026-11-13) | Error, content not returned |
| MCP `notion-search` with an empty query | Only recently viewed pages. Team HQ, which Rahul can open, is missing |

`make notion-access`, 2026-11-14: 18 installed pages, each fetched as Aditi and as Rahul through
MCP. Rahul could open the page shared with him and the teamspace pages, and was denied the
Aditi-only page and the page he had been removed from. Two entries from Notion's People list
returned errors for both and granted nothing. 36 fetches: p50 403 ms, p95 1,135 ms.

A first run had Rahul denied on every page. His token was for his own workspace, picked by
default on the consent screen. Nothing leaked, but it failed silently, so login now refuses a
token for any workspace other than the installed one.

The last row of the table rules out MCP search for finding pages. MCP fetch is used only to check one known
page for one member.

## Decision

Option D.

- **Content:** an admin installs Tessera's public connection once and picks the community's
  teamspaces and top-level pages in Notion's page picker. The picker's full-access limit doesn't
  matter here, because it only decides what is indexed. The crawl lists pages through
  `/v1/search` and reads blocks through the official API. It never decides who sees a page.
- **Access:** each member connects Notion MCP once through OAuth. The email from
  `notion-get-self` must match their Tessera account. Tokens go in the database, encrypted, when
  sign-in arrives in week 3. Until then dev tokens live in `backend/.env`.
- A page gets `user:<id>` for every member whose `notion-fetch` of it succeeds. Nothing else
  grants access: no `anyone`, no `domain:`, no workspace-wide grant.
- Only a successful fetch grants. `object_not_found` removes the grant. Anything else (rate limit,
  expired token, network error) grants nothing and is retried on the next sweep.
- Pages are checked when they are new or changed, and all pages are checked when a member first
  connects.
- The week 6 live check fetches each page entering the LLM context with the asking member's
  token, so a revocation since the last sweep still drops the page.
- A member who never connects sees no Notion content. Pages the admin didn't pick are never
  indexed.

## Open checks

- **Guest:** Zoya tries to connect Notion MCP. If refused, guests see no Notion content.

## Consequences

- The first check for a new member costs one fetch per page, about 3 a second. With 2,000 pages
  their Notion results appear roughly 10 minutes after they connect. Later sweeps check only
  changed pages and new members.
- Each answer that uses Notion pages adds one round of live checks, run in parallel and cached
  for 30 seconds per member. Measured at p50 403 ms and p95 1,135 ms per fetch. Permissions are
  never relaxed to save this time.
- At 1,000 members and 100,000 pages the first sweep would need 100 million fetches. Notion's API
  is the ceiling there, not Tessera.
- MCP access tokens last about 8 hours. Refresh tokens rotate on each use and expire after 30
  days unused or 180 days in all, after which the member has to connect again.
- Only the result status of `notion-fetch` is used, never its text, so a change in Notion's MCP
  output format doesn't break indexing.
- Notion MCP is built for AI assistants. If Notion restricts third-party clients, fall back to B
  for members and record why.
- CI has no live Notion accounts. The leak suite runs against recorded fetch results, and the
  live behaviour is checked on the test workspace with `make notion-access`.
- Notion groups and teamspaces are never read. Access comes only from what each member's token
  can open.
