"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import type { Community } from "@/lib/me";

import styles from "./page.module.css";

function Check() {
  return (
    <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
      <path d="M3 7.5 6 10.5 11 4" fill="none" stroke="currentColor" strokeWidth="1.75" />
    </svg>
  );
}

export function CommunityMenu({
  communities,
  onSwitch,
}: {
  communities: Community[];
  onSwitch: (tenantId: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const menu = useRef<HTMLDivElement>(null);
  const current = communities.find((c) => c.current);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (
        e instanceof KeyboardEvent ? e.key === "Escape" : !menu.current?.contains(e.target as Node)
      )
        setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  if (!current) return null;

  return (
    <div className={styles.communityMenu} ref={menu}>
      <button
        type="button"
        className={styles.communityButton}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <span className={styles.communityName}>{current.name}</span>
        <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
          <path d="M3 4.5 6 7.5 9 4.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
        </svg>
      </button>
      {open && (
        <div className={styles.communityList} role="menu" aria-label="Community and help">
          {communities.length > 1 && (
            <>
              <p className={styles.communityHint}>Switch community</p>
              {communities.map((c) => (
                <button
                  key={c.tenant_id}
                  type="button"
                  role="menuitemradio"
                  aria-checked={c.current}
                  className={styles.communityItem}
                  onClick={() => {
                    setOpen(false);
                    if (!c.current) onSwitch(c.tenant_id);
                  }}
                >
                  <span>{c.name}</span>
                  {c.current && <Check />}
                </button>
              ))}
              <hr className={styles.menuRule} />
            </>
          )}
          <Link href="/" role="menuitem" className={styles.communityItem}>
            All communities
          </Link>
          {current.is_admin && (
            <Link href="/admin" role="menuitem" className={styles.communityItem}>
              Manage {current.name}
            </Link>
          )}
          <Link href="/start" role="menuitem" className={styles.communityItem}>
            Create a community
          </Link>
          <Link href="/help" role="menuitem" className={styles.communityItem}>
            Help and guide
          </Link>
        </div>
      )}
    </div>
  );
}
