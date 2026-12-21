"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { Logo } from "../../../logo";
import { SOURCE_NAMES } from "../../admin";

import styles from "../../admin.module.css";

type Doc = {
  doc_id: string;
  title: string;
  url: string | null;
  updated_at: string | null;
  access: string[];
};

export function SourceDocuments() {
  const { source } = useParams<{ source: string }>();
  const [docs, setDocs] = useState<Doc[] | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "blocked" | "error">("loading");
  const [filter, setFilter] = useState("");

  useEffect(() => {
    fetch(`/api/admin/sources/${encodeURIComponent(source)}/documents`).then(async (r) => {
      if (r.status === 401 || r.status === 403) return setState("blocked");
      if (!r.ok) return setState("error");
      setDocs(await r.json());
      setState("ready");
    });
  }, [source]);

  const name = SOURCE_NAMES[source] ?? source;
  const needle = filter.trim().toLowerCase();
  const shown = (docs ?? []).filter(
    (d) =>
      !needle ||
      d.title.toLowerCase().includes(needle) ||
      d.access.some((a) => a.toLowerCase().includes(needle)),
  );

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
        <p className={styles.eyebrow}>Admin · Sources</p>
        <h1 className={styles.title}>{name}</h1>

        {state === "blocked" && (
          <p className={styles.error} role="alert">
            Only admins of this community can see its documents.
          </p>
        )}
        {state === "error" && (
          <p className={styles.error} role="alert">
            Couldn&apos;t load the documents. Try again.
          </p>
        )}

        {state === "ready" && docs && (
          <>
            <p className={styles.lede}>
              {docs.length} documents. You see each title and who can open it, never the text. To
              change who can open a document, change its sharing in {name}.
            </p>
            <label htmlFor="filter" className={styles.hidden}>
              Filter documents
            </label>
            <input
              id="filter"
              type="search"
              className={`${styles.input} ${styles.filter}`}
              placeholder="Filter by title or by who can open it"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
            {shown.length === 0 ? (
              <p className={styles.empty}>No documents match.</p>
            ) : (
              <ul className={styles.docs}>
                {shown.map((d) => (
                  <li key={d.doc_id} className={styles.doc}>
                    <div className={styles.docHead}>
                      {d.url ? (
                        <a
                          className={styles.docTitle}
                          href={d.url}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          {d.title || "Untitled"}
                        </a>
                      ) : (
                        <span className={styles.docTitle}>{d.title || "Untitled"}</span>
                      )}
                      {d.updated_at && (
                        <span className={styles.docDate}>
                          Edited {new Date(d.updated_at).toLocaleDateString()}
                        </span>
                      )}
                    </div>
                    <div className={styles.chips}>
                      {d.access.length === 0 ? (
                        <span className={styles.nobody}>No member can open this</span>
                      ) : (
                        d.access.map((a) => (
                          <span key={a} className={styles.chip}>
                            {a}
                          </span>
                        ))
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </main>
    </div>
  );
}
