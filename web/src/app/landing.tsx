import Link from "next/link";
import { LockIcon, Logo } from "./logo";

import styles from "./landing.module.css";

export function Landing() {
  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <span className={styles.brand}>
          <Logo />
          Tessera
        </span>
      </header>

      <main className={styles.hero}>
        <section className={styles.pitch}>
          <h1>Ask your community’s docs. See only what you’re allowed to.</h1>
          <p>
            Tessera answers questions from your Google Drive and Notion, with a citation for every
            claim. Each person searches only the pages they can already open.
          </p>
          {/* Full page loads, not fetch: the API sends the browser on to Google. */}
          <div className={styles.ctas}>
            <a className={styles.signIn} href="/api/auth/google/login">
              Sign in with Google
            </a>
            <a className={styles.signUp} href="/api/auth/google/login?signup=true">
              Sign up and create a community
            </a>
          </div>
          <p className={styles.note}>
            Signing up uses your Google account too. You name your community and become its admin.
          </p>
          <p className={styles.note}>
            Works with Google Drive and Notion. GitHub and Discord are coming.
          </p>
        </section>

        <div className={styles.panel}>
          <figure className={styles.example} aria-label="Example answer">
            <figcaption>Aditi asked</figcaption>
            <p className={styles.question}>What is the total budget for Udaan 2027?</p>
            <p>
              The total expenses for Udaan 2027 are Rs 4,50,000, with stage and sound the largest
              item at Rs 1,60,000 <span className={styles.chip}>1</span>
            </p>
            <div className={styles.sources}>
              <span>
                <span className={styles.chip}>1</span> Udaan 2027 budget
              </span>
              <span className={styles.kind}>Google Drive</span>
            </div>
            <p className={styles.lock}>
              <LockIcon />
              Zoya asking the same question would not see the sponsor contract.
            </p>
          </figure>
        </div>
      </main>
      <footer className={styles.footer}>
        <Link href="/privacy">Privacy policy</Link>
        <Link href="/help">Help</Link>
      </footer>
    </div>
  );
}
