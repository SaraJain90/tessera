import type { Metadata } from "next";
import Link from "next/link";

import { Logo } from "../logo";

import styles from "../help/help.module.css";

export const metadata: Metadata = { title: "Privacy policy · Tessera" };

// Set NEXT_PUBLIC_TESSERA_CONTACT_EMAIL in Vercel to show a contact address.
const CONTACT = process.env.NEXT_PUBLIC_TESSERA_CONTACT_EMAIL;

function Contact() {
  return CONTACT ? (
    <a href={`mailto:${CONTACT}`}>{CONTACT}</a>
  ) : (
    <>the support email on Tessera&apos;s Google sign-in screen</>
  );
}

export default function Privacy() {
  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <Link href="/" className={styles.brand}>
          <Logo size={20} />
          Tessera
        </Link>
        <Link href="/" className={styles.back}>
          ← Home
        </Link>
      </header>

      <div className={styles.layout}>
        <main className={styles.article}>
          <p className={styles.eyebrow}>Last updated 22 December 2026</p>
          <h1>Privacy policy</h1>
          <p className={styles.lede}>
            Tessera answers questions from a community&apos;s Google Drive and Notion, and only from
            documents each person can already open. This page says what Tessera stores, why, and how
            to remove it. Tessera is an open-source project, run by its developer.
          </p>

          <section>
            <h2>What Tessera stores</h2>
            <ul>
              <li>
                <strong>When you sign in with Google:</strong> your email address, your Google
                Workspace domain if you have one, and when you last signed in. Tessera asks Google
                only for your name and email at sign-in, never for your files.
              </li>
              <li>
                <strong>Your communities:</strong> their names, members&apos; emails, groups and
                invites, and who the admins are.
              </li>
              <li>
                <strong>When an admin connects Google Drive:</strong> read-only access to that
                admin&apos;s Drive. Tessera reads Google Docs from the folders the admin chose, up
                to 500, newest first: their title, link, last-changed time, text, and who each one
                is shared with (emails, groups and domains). It also stores folder names, so the
                admin can choose folders, and the email of the connected Google account.
              </li>
              <li>
                <strong>Notion,</strong> where it&apos;s connected: page titles and text, and which
                members can open each page.
              </li>
              <li>
                <strong>A sign-in cookie</strong> that keeps you signed in for up to 7 days. The
                server stores only a scrambled form of it.
              </li>
            </ul>
          </section>

          <section>
            <h2>How it&apos;s used</h2>
            <ul>
              <li>
                Only to search a community&apos;s documents and answer its members, each from the
                documents they can open at the source.
              </li>
              <li>
                To write an answer, your question and the passages Tessera found for it are sent to
                Groq, which runs the language model. Tessera doesn&apos;t save your questions in its
                database.
              </li>
              <li>
                Tessera never sells your data, shows ads, or uses your documents to train AI models.
              </li>
              <li>
                Tessera&apos;s use and transfer of information received from Google APIs to any
                other app will adhere to the{" "}
                <a href="https://developers.google.com/terms/api-services-user-data-policy">
                  Google API Services User Data Policy
                </a>
                , including the Limited Use requirements.
              </li>
            </ul>
          </section>

          <section>
            <h2>Where it&apos;s kept, and how it&apos;s protected</h2>
            <ul>
              <li>On a server in Mumbai, India (Amazon Web Services), reached only over HTTPS.</li>
              <li>
                Google and Notion logins are encrypted. The part of Tessera that answers web
                requests can&apos;t read them. Only the background process that syncs documents can.
              </li>
              <li>
                Every search is checked against each document&apos;s sharing twice, in the app and
                again by the database itself.
              </li>
              <li>Server logs can hold request details for a short time, for fixing problems.</li>
            </ul>
          </section>

          <section>
            <h2>Removing your data</h2>
            <ul>
              <li>
                A doc deleted or unshared in Drive leaves Tessera at the next sync, within an hour.
              </li>
              <li>Admins can remove members, which signs them out and ends their access.</li>
              <li>
                You can take back Tessera&apos;s access to your Google account at any time at{" "}
                <a href="https://myaccount.google.com/permissions">
                  myaccount.google.com/permissions
                </a>
                . A connected Drive then stops syncing.
              </li>
              <li>
                To delete a community or everything Tessera holds about you, email <Contact />.
                Deleted data also leaves the backups as they&apos;re replaced.
              </li>
            </ul>
          </section>

          <section>
            <h2>Children</h2>
            <p>Tessera isn&apos;t meant for anyone under 13.</p>
          </section>

          <section>
            <h2>Changes and contact</h2>
            <p>
              If this policy changes, this page shows the new date. Questions go to <Contact />.
            </p>
          </section>
        </main>
      </div>
    </div>
  );
}
