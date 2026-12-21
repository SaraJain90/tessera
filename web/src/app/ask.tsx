"use client";

import { useEffect, useRef, useState } from "react";

import { type AnswerEvent, type Source, streamAnswer } from "@/lib/answer";

import { Landing } from "./landing";
import { LockIcon, Logo } from "./logo";

import styles from "./page.module.css";

type Timing = { firstTokenMs?: number; totalMs?: number };

function sourceKind(url: string | null): string | null {
  if (url?.includes("docs.google.com") || url?.includes("drive.google.com")) return "Google Drive";
  if (url?.includes("notion.")) return "Notion";
  return null;
}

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

function SourceCards({ sources }: { sources: Source[] }) {
  return (
    <ol className={styles.cards}>
      {sources.map((s) => (
        <li key={s.number}>
          <a className={styles.card} href={s.url ?? undefined} target="_blank" rel="noopener noreferrer">
            <span className={styles.cardTitle}>
              <span className={styles.chip}>{s.number}</span>
              {s.title}
            </span>
            {sourceKind(s.url) && <span className={styles.kind}>{sourceKind(s.url)}</span>}
          </a>
        </li>
      ))}
    </ol>
  );
}

type Community = { tenant_id: string; name: string; current: boolean };

export function Ask() {
  // undefined while checking, null when signed out.
  const [email, setEmail] = useState<string | null | undefined>(undefined);
  const [communities, setCommunities] = useState<Community[]>([]);
  const [question, setQuestion] = useState("");
  const [asked, setAsked] = useState("");
  const [answer, setAnswer] = useState("");
  const [sources, setSources] = useState<Source[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [timing, setTiming] = useState<Timing>({});
  const inFlight = useRef<AbortController | null>(null);

  useEffect(() => {
    fetch("/api/auth/me")
      .then((r) => (r.ok ? r.json() : null))
      .then((me) => {
        setEmail(me?.email ?? null);
        setCommunities(me?.communities ?? []);
      })
      .catch(() => setEmail(null));
  }, []);

  function clearAnswer() {
    inFlight.current?.abort();
    setAsked("");
    setAnswer("");
    setSources([]);
    setError(null);
    setTiming({});
  }

  async function switchCommunity(tenantId: string) {
    clearAnswer();
    const r = await fetch("/api/auth/switch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tenant_id: tenantId }),
    });
    if (r.ok) {
      setCommunities((all) => all.map((c) => ({ ...c, current: c.tenant_id === tenantId })));
    } else if (r.status === 401) {
      setEmail(null);
    } else {
      setError("Couldn't switch community. Try again.");
    }
  }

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
    setAsked(question.trim());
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

  if (email === undefined) return null;
  if (email === null) return <Landing />;

  // While answering, show everything being read. Once done, lead with what the answer cites.
  const cited = new Set([...answer.matchAll(/\[(\d+)\]/g)].map((m) => Number(m[1])));
  const done = !busy && answer !== "";
  const shown = done ? sources.filter((s) => cited.has(s.number)) : sources;
  const searched = done ? sources.filter((s) => !cited.has(s.number)) : [];
  const waiting = busy && answer === "" && !error;

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <span className={styles.brand}>
          <Logo size={20} />
          Tessera
        </span>
        <div className={styles.account}>
          {communities.length > 1 ? (
            <select
              className={styles.community}
              aria-label="Community"
              value={communities.find((c) => c.current)?.tenant_id}
              onChange={(e) => switchCommunity(e.target.value)}
            >
              {communities.map((c) => (
                <option key={c.tenant_id} value={c.tenant_id}>
                  {c.name}
                </option>
              ))}
            </select>
          ) : (
            <span className={styles.community}>{communities[0]?.name}</span>
          )}
          <span className={styles.avatar} aria-hidden="true">
            {email[0].toUpperCase()}
          </span>
          <span className={styles.email}>{email}</span>
          <button type="button" className={styles.signOut} onClick={signOut}>
            Sign out
          </button>
        </div>
      </header>

      <div className={styles.layout}>
        <main className={styles.main}>
          <form className={styles.form} onSubmit={ask}>
            <label htmlFor="question" className={styles.hidden}>
              Question
            </label>
            <input
              id="question"
              className={styles.input}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Ask about your community's docs"
              maxLength={500}
              autoFocus
            />
            <button className={styles.ask} disabled={busy || !question.trim()}>
              {busy ? "Answering" : "Ask"}
            </button>
          </form>

          {!asked && (
            <p className={styles.empty}>
              Ask anything your community has written down. Every answer cites its sources, and
              only documents you can open are read.
            </p>
          )}

          {asked && (
            <article className={styles.result} aria-live="polite" aria-busy={busy}>
              <h1 className={styles.question}>{asked}</h1>
              {waiting && (
                <div className={styles.skeleton} aria-label="Reading your documents">
                  <span />
                  <span />
                  <span />
                </div>
              )}
              {error && (
                <p className={styles.error} role="alert">
                  {error}
                </p>
              )}
              {answer && <AnswerText text={answer} sources={sources} />}
              {timing.firstTokenMs !== undefined && (
                <p className={styles.timing}>
                  First words in {Math.round(timing.firstTokenMs)} ms
                  {timing.totalMs !== undefined && ` · done in ${Math.round(timing.totalMs)} ms`}
                </p>
              )}
            </article>
          )}
        </main>

        <aside className={styles.sources}>
          <h2>Sources</h2>
          {sources.length === 0 ? (
            <p className={styles.muted}>
              {done ? "None of the documents you can open matched." : "Sources you can open appear here."}
            </p>
          ) : (
            <>
              <SourceCards sources={shown} />
              {searched.length > 0 && (
                <details className={styles.searched}>
                  <summary>Also searched ({searched.length})</summary>
                  <SourceCards sources={searched} />
                </details>
              )}
            </>
          )}
          <p className={styles.permission}>
            <LockIcon />
            Only documents you can open in Drive and Notion are read for your answers.
          </p>
        </aside>
      </div>
    </div>
  );
}
