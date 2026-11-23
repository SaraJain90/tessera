"use client";

import { useEffect, useRef, useState } from "react";

import { type AnswerEvent, type Source, streamAnswer } from "@/lib/answer";

import styles from "./page.module.css";

type Timing = { firstTokenMs?: number; totalMs?: number };

function AnswerText({ text, sources }: { text: string; sources: Source[] }) {
  // "[2]" becomes a chip that opens source 2. Numbers with no source stay plain text.
  const parts = text.split(/(\[\d+\])/);
  return (
    <p className={styles.answer}>
      {parts.map((part, i) => {
        const number = part.match(/^\[(\d+)\]$/)?.[1];
        const source = number ? sources.find((s) => s.number === Number(number)) : undefined;
        if (!source) return part;
        return (
          <a
            key={i}
            className={styles.chip}
            href={source.url ?? undefined}
            target="_blank"
            rel="noopener noreferrer"
            title={source.title}
          >
            {source.number}
          </a>
        );
      })}
    </p>
  );
}

function SourceList({ sources }: { sources: Source[] }) {
  return (
    <ol>
      {sources.map((s) => (
        <li key={s.number}>
          <span className={styles.chip}>{s.number}</span>
          {s.url ? (
            <a href={s.url} target="_blank" rel="noopener noreferrer">
              {s.title}
            </a>
          ) : (
            s.title
          )}
        </li>
      ))}
    </ol>
  );
}

function SignIn() {
  return (
    <div className={styles.signin}>
      <p>Sign in to search the documents you can open.</p>
      {/* A full page load, not fetch: the API sends the browser on to Google. */}
      <a className={styles.button} href="/api/auth/google/login">
        Sign in with Google
      </a>
    </div>
  );
}

export function Ask() {
  // undefined while checking, null when signed out.
  const [email, setEmail] = useState<string | null | undefined>(undefined);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [sources, setSources] = useState<Source[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [timing, setTiming] = useState<Timing>({});
  const inFlight = useRef<AbortController | null>(null);

  useEffect(() => {
    fetch("/api/auth/me")
      .then((r) => (r.ok ? r.json() : null))
      .then((me) => setEmail(me?.email ?? null))
      .catch(() => setEmail(null));
  }, []);

  async function signOut() {
    inFlight.current?.abort();
    await fetch("/api/auth/logout", { method: "POST" });
    setEmail(null);
  }

  async function ask(event: React.FormEvent) {
    event.preventDefault();
    if (!question.trim()) return;
    inFlight.current?.abort();
    const controller = new AbortController();
    inFlight.current = controller;
    setAnswer("");
    setSources([]);
    setError(null);
    setTiming({});
    setBusy(true);
    const started = performance.now();
    let first = true;
    const onEvent = (e: AnswerEvent) => {
      if (e.event === "sources") setSources(e.data);
      if (e.event === "token") {
        if (first) {
          first = false;
          setTiming({ firstTokenMs: performance.now() - started });
        }
        setAnswer((previous) => previous + e.data.text);
      }
      if (e.event === "error") setError(e.data.message);
    };
    try {
      const status = await streamAnswer(question, onEvent, controller.signal);
      // The session expired or was ended elsewhere.
      if (status === 401) setEmail(null);
    } catch {
      if (!controller.signal.aborted) setError("Lost the connection to Tessera.");
    } finally {
      if (inFlight.current === controller) {
        setTiming((t) => ({ ...t, totalMs: performance.now() - started }));
        setBusy(false);
      }
    }
  }

  // While answering, show everything being read. Once done, lead with what the answer cites.
  const cited = new Set([...answer.matchAll(/\[(\d+)\]/g)].map((m) => Number(m[1])));
  const done = !busy && answer !== "";
  const shown = done ? sources.filter((s) => cited.has(s.number)) : sources;
  const searched = done ? sources.filter((s) => !cited.has(s.number)) : [];

  if (email === undefined) return null;
  if (email === null) return <SignIn />;

  return (
    <div className={styles.layout}>
      <section className={styles.main}>
        <form className={styles.form} onSubmit={ask}>
          <p className={styles.user}>
            Signed in as {email}
            <button type="button" className={styles.link} onClick={signOut}>
              Sign out
            </button>
          </p>
          <div className={styles.row}>
            <input
              className={styles.input}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Ask about your community's docs"
              maxLength={500}
              autoFocus
            />
            <button className={styles.button} disabled={busy || !question.trim()}>
              {busy ? "Answering" : "Ask"}
            </button>
          </div>
        </form>

        {error && <p className={styles.error}>{error}</p>}
        {answer && <AnswerText text={answer} sources={sources} />}
        {timing.firstTokenMs !== undefined && (
          <p className={styles.timing}>
            First words in {Math.round(timing.firstTokenMs)} ms
            {timing.totalMs !== undefined && `, done in ${Math.round(timing.totalMs)} ms`}
          </p>
        )}
      </section>

      <aside className={styles.sources}>
        <h2>Sources</h2>
        {sources.length === 0 ? (
          <p className={styles.muted}>Sources you can open appear here.</p>
        ) : (
          <>
            <SourceList sources={shown} />
            {searched.length > 0 && (
              <details className={styles.searched}>
                <summary>Also searched ({searched.length})</summary>
                <SourceList sources={searched} />
              </details>
            )}
          </>
        )}
      </aside>
    </div>
  );
}
