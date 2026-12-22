# 0014. Admins choose which Drive folders Tessera reads

Status: accepted, 2026-12-21

## Context

The Drive crawl read every Google Doc the connected account could open. A community admin
usually connects a personal account, so that pulled in private docs that have nothing to do with
the community. The admin needs to say "only these folders".

## Decision

- **Folder list from the worker.** Only the worker holds the Google login (0013), so each Drive
  sync saves every folder the account can see into `drive_folders`. The admin page picks from
  that list. A folder created since the last sync appears after the next one.
- **The choice is stored in `source_folders`** through `tessera_admin_set_drive_folders`, a
  SECURITY DEFINER function that checks admin rights inside the database, accepts only folders
  from this community's list, and queues a sync. The API role has no grant on either table.
- **A chosen folder includes every folder inside it**, at any depth (`folders_within`). A
  folder can have several parents, and the walk stops at folders it has seen, so a cycle can't
  hang the sync.
- **No choice means the whole Drive.** That keeps every existing community working unchanged.
  The admin page won't save "only these folders" with nothing ticked, so an empty list never
  means "nothing" by accident.
- **A chosen folder that disappeared reads nothing.** If every chosen folder is gone, Tessera
  reads no Drive docs and says so on the card. It never falls back to the whole Drive, which
  would quietly index the private docs the admin meant to leave out.
- **Docs outside the choice leave the index** on the next sync. The crawl skips them before
  downloading their text, and the existing full-crawl cleanup marks them deleted.

## Consequences

- Choosing folders limits what Tessera reads. It never widens who can open a doc: access still
  comes from each doc's own Drive sharing.
- Only docs whose parent folder is in the chosen tree are read. A doc shared with the account
  but sitting in someone else's folder the account can't see has no visible parent, so it's left
  out once folders are chosen.
- Notion has no folder picker yet.
