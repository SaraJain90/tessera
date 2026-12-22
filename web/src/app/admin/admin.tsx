"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { Logo } from "../logo";

import styles from "./admin.module.css";

type SourceStats = {
  source: string;
  documents: number;
  chunks: number;
  last_synced: string | null;
  last_attempt: string | null;
  last_error: string | null;
  notice: string | null;
  sync_pending: boolean;
};

// Sources the server can crawl on its own. The demo corpus is loaded once, by the operator.
const SYNCABLE = new Set(["google", "notion"]);
type Group = { group_id: string; name: string };
type Member = {
  user_id: string;
  email: string;
  is_admin: boolean;
  group_ids: string[];
  // null: invited. No Google sign-in has proven this email exists and is theirs yet.
  last_signed_in_at: string | null;
};
type Connection = { source: string; account_email: string; connected_at: string };
type Overview = {
  community: string;
  sources: SourceStats[];
  groups: Group[];
  members: Member[];
  connections: Connection[];
};

// What the page says after Google sends the admin back from connecting Drive.
const DRIVE_OUTCOMES: Record<string, { ok: boolean; text: string }> = {
  connected: {
    ok: true,
    text:
      "Google Drive is connected. The first sync has started, and docs show up when it " +
      "finishes. A big Drive takes a few minutes.",
  },
  cancelled: { ok: true, text: "Connecting Google Drive was cancelled. Nothing changed." },
  expired: { ok: false, text: "That attempt expired. Press Connect Google Drive again." },
  "no-drive": {
    ok: false,
    text:
      "Google didn't give Tessera access to Drive. Connect again and tick the box that lets " +
      "Tessera see your Google Drive files.",
  },
  failed: { ok: false, text: "Google didn't accept the connection. Try again." },
  unavailable: {
    ok: false,
    text:
      "Connecting Drive isn't set up on this server yet. The site operator needs to add the " +
      "connect keys.",
  },
};

// A plain link, not fetch: the API sends the browser on to Google.
const CONNECT_DRIVE = "/api/admin/drive/connect";

export const SOURCE_NAMES: Record<string, string> = {
  google: "Google Drive",
  notion: "Notion",
  github: "GitHub",
  slack: "Slack",
};

export function ago(iso: string | null): string {
  if (!iso) return "Never synced";
  const minutes = Math.round((Date.parse(iso) - Date.now()) / 60000);
  const format = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
  if (Math.abs(minutes) < 60) return `Synced ${format.format(minutes, "minute")}`;
  if (Math.abs(minutes) < 60 * 24)
    return `Synced ${format.format(Math.round(minutes / 60), "hour")}`;
  return `Synced ${format.format(Math.round(minutes / (60 * 24)), "day")}`;
}

async function readError(r: Response): Promise<string> {
  const body = await r.json().catch(() => null);
  return typeof body?.detail === "string" ? body.detail : "Something went wrong. Try again.";
}

function GroupPicker({
  groups,
  chosen,
  onChange,
}: {
  groups: Group[];
  chosen: string[];
  onChange: (ids: string[]) => void;
}) {
  if (groups.length === 0) return <p className={styles.muted}>This community has no groups.</p>;
  return (
    <div className={styles.picker}>
      {groups.map((g) => (
        <label key={g.group_id} className={styles.check}>
          <input
            type="checkbox"
            checked={chosen.includes(g.group_id)}
            onChange={(e) =>
              onChange(
                e.target.checked
                  ? [...chosen, g.group_id]
                  : chosen.filter((id) => id !== g.group_id),
              )
            }
          />
          {g.name}
        </label>
      ))}
    </div>
  );
}

function MemberRow({
  member,
  groups,
  onSave,
  onRemove,
}: {
  member: Member;
  groups: Group[];
  onSave: (email: string, groupIds: string[]) => Promise<boolean>;
  onRemove: (member: Member) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [chosen, setChosen] = useState(member.group_ids);
  const names = groups.filter((g) => member.group_ids.includes(g.group_id)).map((g) => g.name);

  return (
    <li className={styles.member}>
      <div className={styles.memberHead}>
        <span className={styles.avatar} aria-hidden="true">
          {member.email[0].toUpperCase()}
        </span>
        <span className={styles.email}>{member.email}</span>
        {member.is_admin && <span className={styles.badge}>Admin</span>}
        {!member.last_signed_in_at && (
          <span className={styles.invited} title="They haven't signed in with Google yet">
            Invited
          </span>
        )}
        {!editing && (
          <span className={styles.actions}>
            {groups.length > 0 && (
              <button type="button" className={styles.link} onClick={() => setEditing(true)}>
                Edit groups
              </button>
            )}
            {!member.is_admin && (
              <button
                type="button"
                className={`${styles.link} ${styles.danger}`}
                onClick={() => onRemove(member)}
              >
                {member.last_signed_in_at ? "Remove" : "Cancel invite"}
              </button>
            )}
          </span>
        )}
      </div>
      {editing ? (
        <div className={styles.edit}>
          <GroupPicker groups={groups} chosen={chosen} onChange={setChosen} />
          <div className={styles.editButtons}>
            <button
              type="button"
              className={styles.primary}
              onClick={async () => {
                if (await onSave(member.email, chosen)) setEditing(false);
              }}
            >
              Save
            </button>
            <button
              type="button"
              className={styles.secondary}
              onClick={() => {
                setChosen(member.group_ids);
                setEditing(false);
              }}
            >
              Cancel
            </button>
          </div>
        </div>
      ) : (
        names.length > 0 && (
          <div className={styles.chips}>
            {names.map((n) => (
              <span key={n} className={styles.chip}>
                {n}
              </span>
            ))}
          </div>
        )
      )}
    </li>
  );
}

export function Admin() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "signed-out" | "forbidden">("loading");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [newGroups, setNewGroups] = useState<string[]>([]);
  const [inviting, setInviting] = useState(false);

  const load = useCallback(async () => {
    const r = await fetch("/api/admin/overview");
    if (r.status === 401) return setState("signed-out");
    if (r.status === 403) return setState("forbidden");
    if (!r.ok) return setError(await readError(r));
    setOverview(await r.json());
    setState("ready");
  }, []);

  // While a sync runs, check every few seconds so the card updates by itself when it ends.
  const syncing =
    (overview?.sources.some((s) => s.sync_pending) ||
      // Connected, first sync not started yet.
      (overview?.connections.some((c) => c.source === "google") &&
        !overview?.sources.some((s) => s.source === "google"))) ??
    false;
  useEffect(() => {
    if (!syncing) return;
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, [syncing, load]);

  async function syncNow(source: string) {
    setError(null);
    setNotice(null);
    const r = await fetch(`/api/admin/sources/${source}/sync`, { method: "POST" });
    if (!r.ok) return setError(await readError(r));
    setNotice(
      `${SOURCE_NAMES[source] ?? source} will sync in a moment. New and changed documents, and ` +
        "sharing changes, show up when it finishes.",
    );
    await load();
  }

  useEffect(() => {
    // Back from connecting Drive: say how it went once, then tidy the address.
    const outcome = DRIVE_OUTCOMES[new URLSearchParams(window.location.search).get("drive") ?? ""];
    if (outcome) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      (outcome.ok ? setNotice : setError)(outcome.text);
      window.history.replaceState(null, "", "/admin");
    }
    // Runs once on open. setState happens after the fetch resolves, not during the effect.
    load();
  }, [load]);

  async function save(memberEmail: string, groupIds: string[]): Promise<boolean> {
    setError(null);
    setNotice(null);
    const r = await fetch("/api/admin/members", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: memberEmail, group_ids: groupIds }),
    });
    if (!r.ok) {
      setError(await readError(r));
      return false;
    }
    await load();
    return true;
  }

  async function add(event: React.FormEvent) {
    event.preventDefault();
    const address = email.trim().toLowerCase();
    if (!address || inviting) return;
    setInviting(true);
    try {
      if (await save(address, newGroups)) {
        setNotice(
          `${address} is invited to ${overview?.community}. They show as Invited until they ` +
            "sign in with that Google account. An address with a typo can never sign in.",
        );
        setEmail("");
        setNewGroups([]);
      }
    } finally {
      setInviting(false);
    }
  }

  async function remove(member: Member) {
    const question = member.last_signed_in_at
      ? `Remove ${member.email}? They lose access right away and are signed out.`
      : `Cancel the invite for ${member.email}?`;
    if (!window.confirm(question)) return;
    setError(null);
    setNotice(null);
    const r = await fetch(`/api/admin/members/${member.user_id}`, { method: "DELETE" });
    if (!r.ok) return setError(await readError(r));
    setNotice(
      member.last_signed_in_at
        ? `${member.email} was removed and signed out.`
        : `The invite for ${member.email} was cancelled.`,
    );
    await load();
  }

  // A Drive connected moments ago has no sync record yet. Show its card straight away.
  const driveConnected =
    overview?.connections.some((c) => c.source === "google") ||
    overview?.sources.some((s) => s.source === "google");
  const sources: SourceStats[] = [...(overview?.sources ?? [])];
  if (
    overview?.connections.some((c) => c.source === "google") &&
    !sources.some((s) => s.source === "google")
  ) {
    sources.unshift({
      source: "google",
      documents: 0,
      chunks: 0,
      last_synced: null,
      last_attempt: null,
      last_error: null,
      notice: null,
      sync_pending: true,
    });
  }

  if (state === "loading") return null;
  if (state === "signed-out" || state === "forbidden") {
    return (
      <div className={styles.blocked}>
        <h1>{state === "signed-out" ? "Sign in first" : "Admins only"}</h1>
        <p>
          {state === "signed-out"
            ? "Sign in to manage your community."
            : "Only admins of this community can open this page."}
        </p>
        <Link href="/" className={styles.primary}>
          Back to Tessera
        </Link>
      </div>
    );
  }
  if (!overview) return null;

  const totalDocs = overview.sources.reduce((n, s) => n + s.documents, 0);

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
          <Link href="/ask" className={styles.back}>
            ← Back to Ask
          </Link>
        </nav>
      </header>

      <main className={styles.main}>
        <p className={styles.eyebrow}>Admin</p>
        <h1 className={styles.title}>{overview.community}</h1>
        <p className={styles.lede}>
          {totalDocs} documents from {overview.sources.length}{" "}
          {overview.sources.length === 1 ? "source" : "sources"} · {overview.members.length}{" "}
          {overview.members.length === 1 ? "member" : "members"}
        </p>

        {error && (
          <p className={styles.error} role="alert">
            {error}
          </p>
        )}
        {notice && (
          <p className={styles.notice} role="status">
            {notice}
          </p>
        )}

        <section className={styles.section}>
          <h2>Sources</h2>
          <p className={styles.muted}>
            Documents and their sharing come from these apps. Change who can see a file there, and
            Tessera follows at the next sync.
          </p>
          <ul className={styles.sources}>
            {!driveConnected && (
              <li className={styles.source}>
                <span className={styles.sourceName}>Google Drive</span>
                <span className={styles.muted}>
                  Not connected. Connect the Google account whose Drive this community should read.
                  Tessera only reads. It never changes your files.
                </span>
                <div className={styles.sourceActions}>
                  <a href={CONNECT_DRIVE} className={styles.syncButton}>
                    Connect Google Drive
                  </a>
                </div>
              </li>
            )}
            {sources.map((s) => {
              const connection = overview.connections.find((c) => c.source === s.source);
              return (
                <li key={s.source} className={styles.source}>
                  <span className={styles.sourceName}>{SOURCE_NAMES[s.source] ?? s.source}</span>
                  <span className={styles.sourceCount}>{s.documents}</span>
                  <span className={styles.muted}>documents · {s.chunks} passages</span>
                  {s.sync_pending ? (
                    <span className={styles.synced} role="status">
                      Syncing now…
                    </span>
                  ) : s.last_error ? (
                    <span className={styles.syncError} role="alert">
                      {s.last_error}
                    </span>
                  ) : (
                    <span className={styles.synced}>{ago(s.last_synced)}</span>
                  )}
                  {s.notice && !s.sync_pending && (
                    <span className={styles.syncNotice}>{s.notice}</span>
                  )}
                  {connection && (
                    <span className={styles.muted}>
                      Connected as {connection.account_email} ·{" "}
                      <a href={CONNECT_DRIVE} className={styles.inlineLink}>
                        Reconnect
                      </a>
                    </span>
                  )}
                  <div className={styles.sourceActions}>
                    <div className={styles.sourceLinks}>
                      <Link href={`/admin/sources/${s.source}`} className={styles.view}>
                        View documents →
                      </Link>
                      {s.source === "google" && (
                        <Link href="/admin/drive-folders" className={styles.view}>
                          Choose folders →
                        </Link>
                      )}
                    </div>
                    {SYNCABLE.has(s.source) && (
                      <button
                        type="button"
                        className={styles.syncButton}
                        disabled={s.sync_pending}
                        onClick={() => syncNow(s.source)}
                      >
                        {s.sync_pending ? "Queued" : "Sync now"}
                      </button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        </section>

        <section className={styles.section}>
          <h2>Members</h2>
          <form className={styles.add} onSubmit={add}>
            <label htmlFor="new-member" className={styles.label}>
              Invite someone by their Google email
            </label>
            <div className={styles.addRow}>
              <input
                id="new-member"
                type="email"
                className={styles.input}
                placeholder="name@gmail.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
              <button type="submit" className={styles.primary} disabled={inviting}>
                {inviting ? "Inviting…" : "Invite"}
              </button>
            </div>
            {overview.groups.length > 0 && (
              <GroupPicker groups={overview.groups} chosen={newGroups} onChange={setNewGroups} />
            )}
          </form>

          <ul className={styles.members}>
            {overview.members.map((m) => (
              <MemberRow
                key={`${m.user_id}:${m.group_ids.join()}`}
                member={m}
                groups={overview.groups}
                onSave={save}
                onRemove={remove}
              />
            ))}
          </ul>
        </section>
      </main>
    </div>
  );
}
