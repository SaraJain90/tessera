"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { type Me, fetchMe, signOut, switchTo } from "@/lib/me";

import { Landing } from "./landing";
import { Logo } from "./logo";

import styles from "./home.module.css";

export function Home() {
  // undefined while checking, null when signed out.
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const router = useRouter();

  useEffect(() => {
    fetchMe().then(setMe);
  }, []);

  async function open(tenantId: string, current: boolean, where: "/ask" | "/admin") {
    setError(null);
    setBusy(`${tenantId}${where}`);
    // Each session belongs to one community, so move there first.
    const status = current ? 200 : await switchTo(tenantId);
    if (status === 401) return setMe(null);
    if (status >= 300) {
      setBusy(null);
      return setError("Couldn't open that community. Try again.");
    }
    router.push(where);
  }

  if (me === undefined) return null;
  if (me === null) return <Landing />;

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <span className={styles.brand}>
          <Logo size={20} />
          Tessera
        </span>
        <div className={styles.account}>
          <Link href="/help" className={styles.help}>
            Help
          </Link>
          <span className={styles.avatar} aria-hidden="true">
            {me.email[0].toUpperCase()}
          </span>
          <span className={styles.email}>{me.email}</span>
          <button
            type="button"
            className={styles.secondary}
            onClick={async () => {
              await signOut();
              setMe(null);
            }}
          >
            Sign out
          </button>
        </div>
      </header>

      <main className={styles.main}>
        <h1 className={styles.title}>Your communities</h1>
        <p className={styles.lede}>
          Pick one to ask its documents. Each community only shows what you can open there.
        </p>
        {error && (
          <p className={styles.error} role="alert">
            {error}
          </p>
        )}

        <ul className={styles.cards}>
          {me.communities.map((c) => (
            <li key={c.tenant_id} className={styles.card}>
              <div className={styles.cardHead}>
                <h2>{c.name}</h2>
                <span className={c.is_admin ? styles.admin : styles.role}>
                  {c.is_admin ? "Admin" : "Member"}
                </span>
              </div>
              <p className={styles.cardText}>
                {c.is_admin
                  ? "Ask its documents, or manage its members and sources."
                  : "Ask questions and get answers with sources you can open."}
              </p>
              <div className={styles.buttons}>
                <button
                  type="button"
                  className={styles.primary}
                  disabled={busy !== null}
                  onClick={() => open(c.tenant_id, c.current, "/ask")}
                >
                  {busy === `${c.tenant_id}/ask` ? "Opening…" : "Ask"}
                </button>
                {c.is_admin && (
                  <button
                    type="button"
                    className={styles.secondary}
                    disabled={busy !== null}
                    onClick={() => open(c.tenant_id, c.current, "/admin")}
                  >
                    {busy === `${c.tenant_id}/admin` ? "Opening…" : "Manage"}
                  </button>
                )}
              </div>
            </li>
          ))}
          <li>
            <Link href="/start" className={styles.createCard}>
              <strong>+ Create a community</strong>
              <span className={styles.cardText}>
                Start your own, connect its Google Drive, and invite people.
              </span>
            </Link>
          </li>
        </ul>

        <p className={styles.footer}>
          New here? Read the <Link href="/help">guide</Link> to see how answers and permissions
          work.
        </p>
      </main>
    </div>
  );
}
