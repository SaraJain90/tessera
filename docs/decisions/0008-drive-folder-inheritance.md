# 0008: Drive folder sharing needs no fan-out in Tessera

**Status:** accepted, 2026-11-14

## Context

The plan said `parent_ids` would record folder ancestry so that unsharing a Drive folder could
fan out to every document inside it. That only matters if Drive leaves it to us. Google's docs
say permissions propagate from folders to their contents, but they don't say whether a file's
`permissions` list shows inherited grants, or whether the Changes API reports the files inside a
folder whose sharing changed. Both were tested on the dev Drive.

## Evidence, 2026-11-14

Test Drive: Aditi's My Drive, `guests-folder` shared with Rahul and Zoya, read with the crawl's
own `drive.readonly` token.

| Check | Result |
| --- | --- |
| New doc in `guests-folder`, never shared directly | Its `permissions` list includes Rahul and Zoya |
| `permissionDetails` on My Drive files | Empty, so a direct grant and an inherited one look the same |
| Zoya removed from `guests-folder` | Gone from all three docs inside within a minute |
| Changes feed after that removal | One change for the folder at 12:14:22, then one for each of the three docs at 12:14:25 |
| Zoya added back, with a doc two folders down | The nested doc lists Zoya, and the feed reports the nested folder and the nested doc |

## Decision

No fan-out code. The crawl keeps reading each file's own `permissions` list, which already holds
what the file inherits. In week 5, sync re-reads every file the Changes API reports, and Drive
reports each file under a changed folder on its own.

`parent_ids` stays as the direct parent folder. It is not used for access.

## Consequences

- Removing someone from a folder reaches Tessera the same way as removing them from a file.
- Tested on My Drive with five files at most two folders deep. A folder with thousands of files
  may take longer to report, and Google does not document a delay. The 5-minute polling, the
  nightly sweep and the live check before answering cover a late or missing change.
- Shared drives are not covered. Drive does not fill `permissions` for shared drive files, so
  their documents get no principals and nobody sees them. Supporting them means reading
  permissions per file, a separate task.
- Since inherited and direct grants look the same, Tessera can't show why someone has access.
  It doesn't need to: only who has access decides what they see.
