-- Invited vs joined (docs/decisions/0012). Safe to run again: `make migrate F=008_member_status.sql`.
--
-- Tessera can't check that an email exists: Google doesn't say, or anyone could test addresses.
-- So adding someone is an invite. They count as joined once a Google sign-in has proven the
-- account exists and is theirs. A typo stays invited and can never sign in.

ALTER TABLE users ADD COLUMN IF NOT EXISTS last_signed_in_at timestamptz;

-- The API records sign-ins, and can change nothing else about a user.
GRANT UPDATE (last_signed_in_at) ON users TO tessera_app;

-- The members list gains the sign-in time. The return type changes, so drop and recreate.
DROP FUNCTION IF EXISTS tessera_admin_members();
CREATE FUNCTION tessera_admin_members()
RETURNS TABLE (
    user_id uuid, email text, is_admin boolean, group_ids uuid[], last_signed_in_at timestamptz
)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public AS $$
BEGIN
    PERFORM tessera_admin_caller();
    RETURN QUERY
        SELECT u.id, u.email, u.is_admin,
               coalesce(array_agg(gm.group_id) FILTER (WHERE gm.group_id IS NOT NULL), '{}'),
               u.last_signed_in_at
        FROM users u
        LEFT JOIN group_members gm ON gm.user_id = u.id
        WHERE u.tenant_id = tessera_tenant()
        GROUP BY u.id
        ORDER BY u.email;
END
$$;
REVOKE ALL ON FUNCTION tessera_admin_members() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION tessera_admin_members() TO tessera_app;
