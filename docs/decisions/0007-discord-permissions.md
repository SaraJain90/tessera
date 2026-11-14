# 0007: Discord channels as groups, membership computed from roles and overrides

**Status:** proposed, 2026-11-13. Accept when the permission tests below pass against a test
server.

## Context

Whether a member can read a Discord channel depends on three things: the permissions of their
roles, the channel's permission overwrites, and whether they own the server or hold
ADMINISTRATOR. Discord documents the algorithm:

1. Owner gets everything. Otherwise OR together the permissions of @everyone and each of the
   member's roles. ADMINISTRATOR means everything and skips overwrites.
2. Apply the channel's @everyone overwrite: deny, then allow.
3. Apply role overwrites: remove the denies of all the member's roles, then add their allows.
4. Apply the member's own overwrite: deny, then allow.

Overwrites can deny. Tessera's chunk filter is `principals && user_principals`, which only adds
access, so "@core can read, but not Rahul" can't be written as a list of principals on a chunk.
Some step has to evaluate the algorithm and produce a plain yes or no per member.

The bot reads roles, channels with their overwrites, and members' roles through the API. From
2026-11-16 Discord hides from a bot every channel it can't view, so the bot can only index
channels it has been let into.

## Options

| Option | Chunk principals | Problem |
| --- | --- | --- |
| A. Users on chunks | `user:` for every member who can read the channel | One role change rewrites `principals` on every chunk of every affected channel |
| B. Roles on chunks | `group:` for each role that can read | Wrong whenever a deny overwrite applies. Leaks |
| C. Channels as groups | `group:` for the channel | Membership must be recomputed when roles, overwrites or members change |
| D. Ask Discord per query | Nothing stored | One API call per member per channel. Discord's computed-permissions endpoints are for checking a few, not indexing |

## Decision

Option C.

- Each indexed channel is a row in `groups` with `source = 'discord'` and the channel ID as
  `external_id`. Its chunks carry `group:<that group>`. Nothing else.
- `group_members` holds the linked Tessera users who can read the channel. "Can read" means
  VIEW_CHANNEL and READ_MESSAGE_HISTORY after overwrites. Without READ_MESSAGE_HISTORY a member
  only sees messages sent while they're online, so they get nothing.
- One pure function computes the permission bits, following Discord's algorithm exactly. It is
  the only place overwrites are evaluated.
- Any role, overwrite or member change recomputes `group_members` for the whole server in one
  transaction. Chunks are never touched. A server has at most a few hundred channels and roles,
  and only linked members are evaluated, so this is cheap.
- Threads:
  - Public threads and forum posts belong to their parent channel's group.
  - A private thread gets its own group. Members are those who can read the parent and are
    either in the thread or hold MANAGE_THREADS.
- Not indexed: DMs, voice channels and channels the bot can't view.
- A member who leaves the server, or whose Discord account isn't linked to Tessera, is in no
  Discord group.

Revocation path: Discord sends GUILD_MEMBER_UPDATE, GUILD_ROLE_UPDATE or CHANNEL_UPDATE over the
gateway. The worker enqueues a `membership` event at priority 0 and recomputes the server's
groups. Since groups resolve at query time, the next search no longer finds the channel.

## Tests

Table-driven tests of the permission function, one case per rule:

- @everyone denied, @core allowed: a @core member reads, others don't
- @core allowed, Rahul denied by a member overwrite: Rahul doesn't read
- Role A denies and role B allows: the member reads, because role allows apply after role denies
- ADMINISTRATOR and the owner read everything regardless of overwrites
- VIEW_CHANNEL allowed, READ_MESSAGE_HISTORY denied: no read
- Private thread: a non-member can't read, a MANAGE_THREADS holder can, nobody reads without the
  parent's VIEW_CHANNEL

Leak tests: Zoya searches for text from the @core-only channel and from a private thread, and
gets nothing. After a role removal is processed, Rahul stops finding @core content.

A dev command compares the function with Discord's computed-permissions endpoints for every
linked member and channel on the test server. Any mismatch fails the check.

## Consequences

- The function must track Discord's algorithm. If Discord adds a bit that affects reading, it
  has to be added here. The dev comparison catches drift.
- Recomputing a whole server costs 2 requests for roles and channels, plus member lists at up
  to 1,000 members a request.
- The worker holds a gateway connection for permission events. That needs the GUILD_MEMBERS
  privileged intent, free for apps under 10,000 users.
- A server admin decides what Tessera can index by deciding what the bot can view.
- Users link their Discord account through Discord sign-in (`identify` scope), never by email.
- How messages group into documents (per thread, per channel per day) is decided with the
  connector, not here.
