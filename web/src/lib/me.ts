export type Community = { tenant_id: string; name: string; current: boolean; is_admin: boolean };

export type Me = {
  email: string;
  is_admin: boolean;
  community: string;
  communities: Community[];
};

/** The signed-in person, or null when signed out. */
export async function fetchMe(): Promise<Me | null> {
  const r = await fetch("/api/auth/me").catch(() => null);
  return r?.ok ? r.json() : null;
}

/** Moves the session into another community. Returns the HTTP status. */
export async function switchTo(tenantId: string): Promise<number> {
  const r = await fetch("/api/auth/switch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tenant_id: tenantId }),
  });
  return r.status;
}

export async function signOut(): Promise<void> {
  await fetch("/api/auth/logout", { method: "POST" });
}
