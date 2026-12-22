import type { Metadata } from "next";

import { DriveFolders } from "./drive-folders";

export const metadata: Metadata = { title: "Drive folders · Admin · Tessera" };

export default function DriveFoldersPage() {
  return <DriveFolders />;
}
