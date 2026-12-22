"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { Logo } from "../../logo";

import styles from "../admin.module.css";

type Folder = {
  folder_id: string;
  // null: chosen earlier, but the last sync could no longer find it.
  name: string | null;
  parent_ids: string[];
  chosen: boolean;
};

type Row = { folder: Folder; depth: number; path: string };

// Folders in tree order. A folder with several parents shows under the first one, and a folder
// already shown is never shown again, so a cycle from Drive can't loop forever.
function treeRows(folders: Folder[]): Row[] {
  const known = new Map(folders.filter((f) => f.name).map((f) => [f.folder_id, f]));
  const children = new Map<string, Folder[]>();
  const roots: Folder[] = [];
  for (const f of known.values()) {
    const parent = f.parent_ids.find((p) => known.has(p));
    if (parent) children.set(parent, [...(children.get(parent) ?? []), f]);
    else roots.push(f);
  }
  const byName = (a: Folder, b: Folder) => (a.name ?? "").localeCompare(b.name ?? "");
  const rows: Row[] = [];
  const seen = new Set<string>();
  const walk = (list: Folder[], depth: number, path: string) => {
    for (const f of [...list].sort(byName)) {
      if (seen.has(f.folder_id)) continue;
      seen.add(f.folder_id);
      const here = path ? `${path} / ${f.name}` : (f.name ?? "");
      rows.push({ folder: f, depth, path: here });
      walk(children.get(f.folder_id) ?? [], depth + 1, here);
    }
  };
  walk(roots, 0, "");
  return rows;
}

export function DriveFolders() {
  const [folders, setFolders] = useState<Folder[] | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "blocked" | "error">("loading");
  const [onlyChosen, setOnlyChosen] = useState(false);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [filter, setFilter] = useState("");
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/admin/drive/folders").then(async (r) => {
      if (r.status === 401 || r.status === 403) return setState("blocked");
      if (!r.ok) return setState("error");
      const found: Folder[] = await r.json();
      const picked = new Set(found.filter((f) => f.chosen).map((f) => f.folder_id));
      setFolders(found);
      setChosen(picked);
      setOnlyChosen(picked.size > 0);
      setState("ready");
    });
  }, []);

  const rows = useMemo(() => treeRows(folders ?? []), [folders]);
  const missing = (folders ?? []).filter((f) => !f.name && chosen.has(f.folder_id));

  // The chosen folder that already covers each folder, so its subfolders show as included.
  const coveredBy = useMemo(() => {
    const parents = new Map((folders ?? []).map((f) => [f.folder_id, f.parent_ids]));
    const names = new Map((folders ?? []).map((f) => [f.folder_id, f.name]));
    const found = new Map<string, string>();
    for (const f of folders ?? []) {
      const todo = [...f.parent_ids];
      const seen = new Set<string>();
      while (todo.length) {
        const id = todo.pop()!;
        if (seen.has(id)) continue;
        seen.add(id);
        if (chosen.has(id)) {
          found.set(f.folder_id, names.get(id) ?? "a chosen folder");
          break;
        }
        todo.push(...(parents.get(id) ?? []));
      }
    }
    return found;
  }, [folders, chosen]);

  const needle = filter.trim().toLowerCase();
  const shown = needle ? rows.filter((r) => r.path.toLowerCase().includes(needle)) : rows;

  function toggle(id: string) {
    setNotice(null);
    setChosen((now) => {
      const next = new Set(now);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  async function save() {
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      // A folder already inside another chosen one adds nothing, so it isn't saved.
      const ids = onlyChosen ? [...chosen].filter((id) => !coveredBy.has(id)) : [];
      const r = await fetch("/api/admin/drive/folders", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ folder_ids: ids }),
      });
      if (!r.ok) {
        const body = await r.json().catch(() => null);
        setError(typeof body?.detail === "string" ? body.detail : "Couldn't save. Try again.");
        return;
      }
      if (!onlyChosen) setChosen(new Set());
      setNotice(
        onlyChosen
          ? "Saved. Tessera is syncing Drive now. Docs outside these folders leave search " +
              "when the sync finishes."
          : "Saved. Tessera is syncing your whole Drive now.",
      );
    } finally {
      setSaving(false);
    }
  }

  const nothingPicked = onlyChosen && chosen.size === 0;

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <Link href="/" className={styles.brand}>
          <Logo size={20} />
          Tessera
        </Link>
        <nav className={styles.nav}>
          <Link href="/help" className={styles.back}>
            Help
          </Link>
          <Link href="/admin" className={styles.back}>
            ← Back to admin
          </Link>
        </nav>
      </header>

      <main className={styles.main}>
        <p className={styles.eyebrow}>Admin · Google Drive</p>
        <h1 className={styles.title}>Which folders can Tessera read?</h1>

        {state === "blocked" && (
          <p className={styles.error} role="alert">
            Only admins of this community can choose Drive folders.
          </p>
        )}
        {state === "error" && (
          <p className={styles.error} role="alert">
            Couldn&apos;t load the folders. Try again.
          </p>
        )}

        {state === "ready" && folders && (
          <>
            <fieldset className={styles.scope}>
              <legend className={styles.hidden}>What Tessera reads from Drive</legend>
              <label className={styles.check}>
                <input
                  type="radio"
                  name="scope"
                  checked={!onlyChosen}
                  onChange={() => {
                    setOnlyChosen(false);
                    setNotice(null);
                  }}
                />
                Every Google Doc the connected account can open
              </label>
              <label className={styles.check}>
                <input
                  type="radio"
                  name="scope"
                  checked={onlyChosen}
                  onChange={() => {
                    setOnlyChosen(true);
                    setNotice(null);
                  }}
                />
                Only the folders I choose, and everything inside them
              </label>
            </fieldset>

            {onlyChosen && (
              <>
                {missing.length > 0 && (
                  <div className={styles.error} role="alert">
                    {missing.length === 1 ? "A chosen folder" : `${missing.length} chosen folders`}{" "}
                    can no longer be found in Drive, so nothing is read from{" "}
                    {missing.length === 1 ? "it" : "them"}. It may have been deleted, or unshared
                    from the connected account.{" "}
                    <button
                      type="button"
                      className={styles.link}
                      onClick={() =>
                        setChosen((now) => {
                          const next = new Set(now);
                          missing.forEach((f) => next.delete(f.folder_id));
                          return next;
                        })
                      }
                    >
                      Forget {missing.length === 1 ? "it" : "them"}
                    </button>
                  </div>
                )}

                {rows.length === 0 ? (
                  <p className={styles.empty}>
                    Tessera hasn&apos;t listed your Drive folders yet. Go back, press{" "}
                    <strong>Sync now</strong> on Google Drive, then come back here.
                  </p>
                ) : (
                  <>
                    <p className={styles.lede}>
                      {chosen.size === 0
                        ? "Tick the folders Tessera may read."
                        : `${chosen.size} chosen.`}{" "}
                      Folders come from the last sync. If a new folder is missing, sync first.
                    </p>
                    <label htmlFor="folder-filter" className={styles.hidden}>
                      Find a folder
                    </label>
                    <input
                      id="folder-filter"
                      type="search"
                      className={`${styles.input} ${styles.filter}`}
                      placeholder="Find a folder"
                      value={filter}
                      onChange={(e) => setFilter(e.target.value)}
                    />
                    {shown.length === 0 ? (
                      <p className={styles.empty}>No folders match.</p>
                    ) : (
                      <ul className={styles.tree}>
                        {shown.map(({ folder, depth, path }) => {
                          const parent = coveredBy.get(folder.folder_id);
                          return (
                            <li
                              key={folder.folder_id}
                              style={{ paddingLeft: needle ? 0 : depth * 24 }}
                            >
                              <label className={styles.check}>
                                <input
                                  type="checkbox"
                                  checked={!!parent || chosen.has(folder.folder_id)}
                                  disabled={!!parent}
                                  onChange={() => toggle(folder.folder_id)}
                                />
                                {needle ? path : folder.name}
                                {parent && (
                                  <span className={styles.muted}>included with {parent}</span>
                                )}
                              </label>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </>
                )}
              </>
            )}

            <div className={styles.saveRow}>
              <button
                type="button"
                className={styles.primary}
                disabled={saving || nothingPicked}
                onClick={save}
              >
                {saving ? "Saving…" : "Save"}
              </button>
              {nothingPicked && <span className={styles.muted}>Choose at least one folder.</span>}
            </div>

            {notice && (
              <p className={styles.notice} role="status">
                {notice}
              </p>
            )}
            {error && (
              <p className={styles.error} role="alert">
                {error}
              </p>
            )}
          </>
        )}
      </main>
    </div>
  );
}
