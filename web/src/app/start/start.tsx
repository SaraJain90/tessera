"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { fetchMe, signOut } from "@/lib/me";

import { Logo } from "../logo";

import styles from "../home.module.css";

// new: just signed in with Google, in no community yet. another: a member making one more.
type Who = { mode: "new" | "another"; email: string } | { mode: "signed-out" };

export function Start() {
  const [who, setWho] = useState<Who | null>(null);
  const [name, setName] = useState("");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expired, setExpired] = useState(false);
  const router = useRouter();

  useEffect(() => {
    (async () => {
      const r = await fetch("/api/auth/signup").catch(() => null);
      if (r?.ok) return setWho({ mode: "new", email: (await r.json()).email });
      const me = await fetchMe();
      setWho(me ? { mode: "another", email: me.email } : { mode: "signed-out" });
    })();
  }, []);

  async function create(event: React.FormEvent) {
    event.preventDefault();
    if (creating) return;
    setCreating(true);
    setError(null);
    try {
      const r = await fetch("/api/communities", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      });
      if (r.status === 201) {
        router.push("/admin");
        return;
      }
      if (r.status === 401) return setExpired(true);
      const body = await r.json().catch(() => null);
      setError(typeof body?.detail === "string" ? body.detail : "Couldn't create it. Try again.");
    } finally {
      setCreating(false);
    }
  }

  if (who === null) return null;

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <Link href="/" className={styles.brand}>
          <Logo size={20} />
          Tessera
        </Link>
        <div className={styles.account}>
          <Link href="/help" className={styles.help}>
            Help
          </Link>
          {who.mode !== "signed-out" && (
            <button
              type="button"
              className={styles.secondary}
              onClick={async () => {
                await signOut();
                router.push("/");
              }}
            >
              Sign out
            </button>
          )}
        </div>
      </header>

      <main className={styles.main}>
        <h1 className={styles.title}>Create your community</h1>

        {who.mode === "signed-out" || expired ? (
          <>
            <p className={styles.lede}>
              {expired
                ? "Your sign-up expired. Sign in again to carry on."
                : "Sign in with Google first. If you're not in a community yet, you'll come back here to create one."}
            </p>
            <a className={styles.primary} href="/api/auth/google/login?signup=true">
              Sign in with Google
            </a>
          </>
        ) : (
          <>
            <p className={styles.lede}>
              {who.mode === "new" ? (
                <>
                  Signed in as <strong>{who.email}</strong>. You&apos;re not in any community yet.
                  Create one and you&apos;ll be its admin: you connect its Google Drive and invite
                  its members.
                </>
              ) : (
                <>
                  You&apos;ll be the admin of the new community, signed in as{" "}
                  <strong>{who.email}</strong>. Your other communities stay as they are.
                </>
              )}
            </p>

            <form className={styles.createForm} onSubmit={create}>
              <label htmlFor="community-name" className={styles.label}>
                Community name
              </label>
              <input
                id="community-name"
                className={styles.input}
                placeholder="Robotics Club, Class of 2027, ..."
                value={name}
                maxLength={60}
                onChange={(e) => setName(e.target.value)}
                required
              />
              <button
                type="submit"
                className={styles.primary}
                disabled={creating || name.trim().length < 2}
              >
                {creating ? "Creating…" : "Create community"}
              </button>
            </form>

            {error && (
              <p className={styles.error} role="alert">
                {error}
              </p>
            )}

            {who.mode === "new" && (
              <p className={styles.footer}>
                Waiting for an invite instead? Ask your community&apos;s admin to invite{" "}
                <strong>{who.email}</strong>, then sign in again.
              </p>
            )}
          </>
        )}
      </main>
    </div>
  );
}
