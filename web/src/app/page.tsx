import { Ask } from "./ask";

import styles from "./page.module.css";

export default function Home() {
  return (
    <main className={styles.page}>
      <header className={styles.header}>
        <h1>Tessera</h1>
        <p>Answers from the documents you can open, and nothing else.</p>
      </header>
      <Ask />
    </main>
  );
}
