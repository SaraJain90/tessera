import type { Metadata } from "next";
import Link from "next/link";

import { Logo } from "../logo";

import styles from "./help.module.css";

export const metadata: Metadata = { title: "Help · Tessera" };

const SECTIONS = [
  ["start", "Getting started"],
  ["asking", "Asking questions"],
  ["permissions", "Why you see what you see"],
  ["communities", "Communities"],
  ["admins", "For admins"],
  ["faq", "Common questions"],
] as const;

export default function Help() {
  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <Link href="/" className={styles.brand}>
          <Logo size={20} />
          Tessera
        </Link>
        <Link href="/" className={styles.back}>
          ← Your communities
        </Link>
      </header>

      <div className={styles.layout}>
        <nav className={styles.toc} aria-label="On this page">
          <p className={styles.tocTitle}>On this page</p>
          {SECTIONS.map(([id, label]) => (
            <a key={id} href={`#${id}`}>
              {label}
            </a>
          ))}
        </nav>

        <main className={styles.article}>
          <p className={styles.eyebrow}>Help and guide</p>
          <h1>How Tessera works</h1>
          <p className={styles.lede}>
            Tessera answers questions from your community&apos;s Google Drive and Notion. Every
            answer cites its sources, and you only ever get answers from documents you can already
            open.
          </p>

          <section id="start">
            <h2>Getting started</h2>
            <ol>
              <li>
                <strong>Sign in with Google</strong> using the email your community added you with.
              </li>
              <li>
                You land on <strong>Your communities</strong>. Each card is a community you belong
                to.
              </li>
              <li>
                Click <strong>Ask</strong> on a community to search its documents. If you run that
                community, you also see <strong>Manage</strong>.
              </li>
            </ol>
            <p>
              Not in a community yet? Tessera offers to create one, or ask your community&apos;s
              admin to invite your email and sign in again.
            </p>
          </section>

          <section id="asking">
            <h2>Asking questions</h2>
            <ul>
              <li>
                Ask in plain words, in <strong>English or Hinglish</strong>: &ldquo;What is the
                total budget for the fest?&rdquo; or &ldquo;sponsor ka contract kab sign hua?&rdquo;
              </li>
              <li>
                Answers appear word by word. Numbers like <span className={styles.chip}>1</span> are
                citations: click one to open the document it came from.
              </li>
              <li>
                The <strong>Sources</strong> panel lists what the answer used, plus what else was
                read.
              </li>
              <li>
                <strong>
                  &ldquo;I couldn&apos;t find this in the documents you can open&rdquo;
                </strong>{" "}
                means none of your documents answer it. Tessera says so instead of guessing.
              </li>
            </ul>
            <h3>Tips for better answers</h3>
            <ul>
              <li>Ask a full question rather than one word.</li>
              <li>Use the names your documents use: event names, people, clauses.</li>
              <li>Ask one thing at a time.</li>
            </ul>
          </section>

          <section id="permissions">
            <h2>Why you see what you see</h2>
            <p>
              Tessera copies sharing from Google Drive and Notion. If a file is shared with you
              there, Tessera can use it for your answers. If it isn&apos;t, Tessera never reads it
              for you, not even to say that it exists.
            </p>
            <ul>
              <li>
                Two people can ask the same question and get <strong>different answers</strong>,
                because they can open different documents. That&apos;s on purpose.
              </li>
              <li>Permissions are checked on every single search, in two separate places.</li>
              <li>
                If you think you should see a document, ask its owner to share it with you in Drive
                or Notion. Tessera follows at the next sync, within an hour.
              </li>
            </ul>
          </section>

          <section id="communities">
            <h2>Communities</h2>
            <p>
              A community is one group&apos;s documents and members, like a college fest team or an
              open-source project. Communities never mix: an answer in one never uses another&apos;s
              documents.
            </p>
            <p>
              If you&apos;re in more than one, switch from the <strong>menu at the top</strong> of
              the Ask page, or go back to <strong>Your communities</strong>. The same menu has this
              guide.
            </p>
            <p>
              <strong>Create your own:</strong> sign in with Google. If you&apos;re not in any
              community yet, Tessera asks you to name one, and you become its admin. Already a
              member somewhere? Use <strong>Create a community</strong> on the home page or in the
              menu. Each person can create up to 3.
            </p>
          </section>

          <section id="admins">
            <h2>For admins</h2>
            <p>
              Admins run one community. Being admin of one community gives no rights in another.
              Open <strong>Manage</strong> from Your communities or from the menu.
            </p>
            <h3>Sources</h3>
            <ul>
              <li>
                Each card shows how many documents came from Google Drive or Notion, and when the
                last sync finished.
              </li>
              <li>
                Tessera <strong>syncs on its own every hour</strong>. After adding or sharing a
                document, press <strong>Sync now</strong> to bring it in straight away. The card
                says &ldquo;Syncing now&hellip;&rdquo; and updates by itself when it&apos;s done.
              </li>
              <li>
                A <strong>red message</strong> means the last sync failed, for example because a
                login expired. Answers keep using what the last good sync saved until it&apos;s
                fixed. A <strong>yellow note</strong> means the sync worked but left something out,
                like a member whose Notion login expired: they get no Notion pages until they
                reconnect.
              </li>
              <li>
                <strong>Connect Google Drive</strong> on the Manage page. Pick the Google account
                whose Drive the community should read, and tick the box that lets Tessera see your
                Drive files. Tessera only reads, never changes anything. The first sync starts
                straight away, and Tessera then syncs every hour by itself. To use another account,
                press <strong>Reconnect</strong>. Each community reads up to 500 Google Docs, newest
                first. If your Drive has more, choose folders to pick which ones.
              </li>
              <li>
                On the Google Drive card, <strong>Choose folders</strong> picks what Tessera reads.
                By default it reads every Google Doc the connected account can open. Pick folders
                and it reads only those, plus everything inside them. Saving starts a sync, and docs
                outside your folders leave search when it finishes. A new folder shows up in the
                list after the next sync.
              </li>
              <li>
                Click a card to see <strong>every document&apos;s title and who can open it</strong>
                . You see titles and access, never the text, unless the document is also shared with
                you.
              </li>
              <li>
                &ldquo;No member can open this&rdquo; means it&apos;s shared only with people who
                aren&apos;t members yet. Add them, or change the sharing in Drive or Notion.
              </li>
            </ul>
            <h3>Members</h3>
            <ul>
              <li>
                <strong>Invite:</strong> type their Google email and tick their groups. They show as{" "}
                <strong>Invited</strong> until they first sign in with that Google account, which
                proves the account is real and theirs. An address with a typo stays Invited and can
                never sign in, so cancel it and invite the right one.
              </li>
              <li>
                <strong>Edit groups:</strong> groups decide which group-shared documents someone can
                open.
              </li>
              <li>
                <strong>Remove:</strong> they lose access at once and are signed out everywhere.
              </li>
              <li>
                Admins can&apos;t be removed from this page, so a community can never lose its last
                admin by accident. New admins are added by the site operator.
              </li>
            </ul>
            <p className={styles.note}>
              Adding someone doesn&apos;t give them every document. They still only see files shared
              with them, their groups, or everyone.
            </p>
          </section>

          <section id="faq">
            <h2>Common questions</h2>
            <h3>I edited a document but the answer is old.</h3>
            <p>
              Changes show up after the next sync, within an hour. An admin can press{" "}
              <strong>Sync now</strong> on the Manage page to bring them in straight away.
            </p>
            <h3>Can an admin read my private documents?</h3>
            <p>
              No. Admins see titles and who can open each document, never its text, unless it&apos;s
              shared with them too.
            </p>
            <h3>Does Tessera change anything in Drive or Notion?</h3>
            <p>No. It only reads. Sharing is always changed in Drive or Notion itself.</p>
            <h3>Something looks wrong.</h3>
            <p>Tell your community admin, with the question you asked and what you expected.</p>
          </section>
        </main>
      </div>
    </div>
  );
}
