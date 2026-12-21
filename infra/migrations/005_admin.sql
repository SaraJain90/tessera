-- Community admins (docs/decisions/0012). Safe to run again: `make migrate F=005_admin.sql`.
--
-- The API role still has no write grant on users or group_members. Admin changes go through the
-- SECURITY DEFINER functions below, and each one checks, inside the database, that the scoped
-- caller is an admin of the scoped tenant. An endpoint that forgot its own check still fails.

ALTER TABLE users ADD COLUMN IF NOT EXISTS is_admin boolean NOT NULL DEFAULT false;

-- The caller, as acl.principals.set_scope scoped this transaction. NULL when unscoped.
CREATE OR REPLACE FUNCTION tessera_admin_caller() RETURNS uuid
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public AS $$
DECLARE
    caller uuid;
BEGIN
    SELECT u.id INTO caller
    FROM users u
    WHERE u.tenant_id = tessera_tenant()
      AND u.is_admin
      AND 'user:' || u.id = ANY (tessera_principals());
    IF caller IS NULL THEN
        RAISE EXCEPTION 'not an admin of this community' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN caller;
END
$$;

CREATE OR REPLACE FUNCTION tessera_admin_members()
RETURNS TABLE (user_id uuid, email text, is_admin boolean, group_ids uuid[])
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public AS $$
BEGIN
    PERFORM tessera_admin_caller();
    RETURN QUERY
        SELECT u.id, u.email, u.is_admin,
               coalesce(array_agg(gm.group_id) FILTER (WHERE gm.group_id IS NOT NULL), '{}')
        FROM users u
        LEFT JOIN group_members gm ON gm.user_id = u.id
        WHERE u.tenant_id = tessera_tenant()
        GROUP BY u.id
        ORDER BY u.email;
END
$$;

CREATE OR REPLACE FUNCTION tessera_admin_groups()
RETURNS TABLE (group_id uuid, name text, source text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public AS $$
BEGIN
    PERFORM tessera_admin_caller();
    RETURN QUERY
        SELECT g.id, g.name, g.source FROM groups g
        WHERE g.tenant_id = tessera_tenant()
        ORDER BY g.name;
END
$$;

-- Counts every live document, not only the ones the admin can open: an admin manages the
-- index, they don't get to read it. Titles and text never leave this function.
CREATE OR REPLACE FUNCTION tessera_admin_sources()
RETURNS TABLE (source text, documents bigint, chunks bigint, last_synced timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public AS $$
BEGIN
    PERFORM tessera_admin_caller();
    RETURN QUERY
        SELECT d.source,
               count(DISTINCT d.id),
               count(c.id),
               (SELECT s.last_success_at FROM sync_cursors s
                WHERE s.tenant_id = tessera_tenant() AND s.source = d.source)
        FROM documents d
        LEFT JOIN chunks c ON c.doc_id = d.id
        WHERE d.tenant_id = tessera_tenant() AND d.deleted_at IS NULL
        GROUP BY d.source
        ORDER BY d.source;
END
$$;

-- Adds the member if new, then sets their groups to exactly p_group_ids. Returns their id.
CREATE OR REPLACE FUNCTION tessera_admin_set_member(p_email text, p_group_ids uuid[])
RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    member uuid;
BEGIN
    PERFORM tessera_admin_caller();
    IF p_email !~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' THEN
        RAISE EXCEPTION 'not an email address' USING ERRCODE = 'invalid_parameter_value';
    END IF;
    -- Every group must belong to this tenant, or the whole change is refused.
    IF EXISTS (
        SELECT 1 FROM unnest(p_group_ids) AS gid
        WHERE NOT EXISTS (SELECT 1 FROM groups g WHERE g.id = gid AND g.tenant_id = tessera_tenant())
    ) THEN
        RAISE EXCEPTION 'unknown group' USING ERRCODE = 'invalid_parameter_value';
    END IF;

    INSERT INTO users (tenant_id, email) VALUES (tessera_tenant(), lower(p_email))
    ON CONFLICT (tenant_id, email) DO UPDATE SET email = EXCLUDED.email
    RETURNING id INTO member;

    DELETE FROM group_members gm
    WHERE gm.user_id = member AND gm.group_id <> ALL (p_group_ids);
    INSERT INTO group_members (group_id, user_id)
    SELECT gid, member FROM unnest(p_group_ids) AS gid
    ON CONFLICT DO NOTHING;
    RETURN member;
END
$$;

-- Removing a member ends their sessions too (sessions.user_id cascades).
CREATE OR REPLACE FUNCTION tessera_admin_remove_member(p_user_id uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    target_is_admin boolean;
BEGIN
    PERFORM tessera_admin_caller();
    SELECT u.is_admin INTO target_is_admin
    FROM users u WHERE u.id = p_user_id AND u.tenant_id = tessera_tenant();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'no such member' USING ERRCODE = 'no_data_found';
    END IF;
    -- Admins are changed by the operator, so a community can never lose its last admin here.
    IF target_is_admin THEN
        RAISE EXCEPTION 'admins cannot be removed here' USING ERRCODE = 'check_violation';
    END IF;
    DELETE FROM users WHERE id = p_user_id;
END
$$;

REVOKE ALL ON FUNCTION
    tessera_admin_caller(), tessera_admin_members(), tessera_admin_groups(),
    tessera_admin_sources(), tessera_admin_set_member(text, uuid[]),
    tessera_admin_remove_member(uuid)
FROM PUBLIC;
GRANT EXECUTE ON FUNCTION
    tessera_admin_members(), tessera_admin_groups(), tessera_admin_sources(),
    tessera_admin_set_member(text, uuid[]), tessera_admin_remove_member(uuid)
TO tessera_app;
