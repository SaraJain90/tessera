import type { Metadata } from "next";
import { Suspense } from "react";

import { SourceDocuments } from "./source-documents";

export const metadata: Metadata = { title: "Source · Admin · Tessera" };

// The source name comes from the URL, which only exists at request time.
export default function SourcePage() {
  return (
    <Suspense fallback={null}>
      <SourceDocuments />
    </Suspense>
  );
}
