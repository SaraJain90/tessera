import type { Metadata } from "next";

import { Start } from "./start";

export const metadata: Metadata = { title: "Create a community · Tessera" };

export default function StartPage() {
  return <Start />;
}
