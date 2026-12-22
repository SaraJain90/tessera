-- Admins choose which Google Drive folders Tessera reads (docs/decisions/0014).
-- Safe to run again: `make migrate F=009_drive_folders.sql`.

-- Every folder the connected Drive account could see at the last sync. The worker replaces this
-- list on each Drive sync. The API has no Google login, so the admin page picks from here.
CREATE TABLE IF NOT EXISTS drive_folders (
    tenant_id   uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    folder_id   text NOT NULL,
    name        text NOT NULL,
    parent_ids  text[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (tenant_id, folder_id)
);

-- The folders an admin chose. A chosen folder includes everything inside it, at any depth.
-- No rows means the whole Drive, which is how every community worked before this migration.
CREATE TABLE IF NOT EXISTS source_folders (
    tenant_id   uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    source      text NOT NULL CHECK (source = 'google'),
    folder_id   text NOT NULL,
    chosen_by   uuid REFERENCES users(id) ON DELETE SET NULL,
    chosen_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, source, folder_id)
);

-- No grants on either table to the API role. It goes through the two functions below.

-- The folder list for the admin page. A chosen folder the last sync no longer found (deleted,
-- or unshared from the connected account) still shows, with a NULL name, so the admin sees why.
CREATE OR REPLACE FUNCTION tessera_admin_drive_folders()
RETURNS TABLE (folder_id text, name text, parent_ids text[], chosen boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public AS $$
BEGIN
    PERFORM tessera_admin_caller();
    RETURN QUERY
        SELECT coalesce(f.folder_id, s.folder_id),
               f.name,
               coalesce(f.parent_ids, '{}'),
               s.folder_id IS NOT NULL
        FROM (SELECT * FROM drive_folders WHERE tenant_id = tessera_tenant()) f
        FULL JOIN (
            SELECT * FROM source_folders WHERE tenant_id = tessera_tenant() AND source = 'google'
        ) s ON s.folder_id = f.folder_id
        ORDER BY f.name NULLS LAST;
END
$$;

-- Replaces the choice with exactly p_folder_ids (empty: the whole Drive), then queues a sync so
-- the index follows. Only folders from the last sync's list can be newly chosen. Returns whether
-- a new sync was queued (false when one is already queued or running).
CREATE OR REPLACE FUNCTION tessera_admin_set_drive_folders(p_folder_ids text[])
RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    caller uuid;
    queued int;
BEGIN
    caller := tessera_admin_caller();
    IF EXISTS (
        SELECT 1 FROM unnest(coalesce(p_folder_ids, '{}')) AS want(id)
        WHERE NOT EXISTS (
            SELECT 1 FROM drive_folders f WHERE f.tenant_id = tessera_tenant() AND f.folder_id = want.id
        )
        AND NOT EXISTS (
            SELECT 1 FROM source_folders s
            WHERE s.tenant_id = tessera_tenant() AND s.source = 'google' AND s.folder_id = want.id
        )
    ) THEN
        RAISE EXCEPTION 'that folder is not in this community''s Drive'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    DELETE FROM source_folders
    WHERE tenant_id = tessera_tenant() AND source = 'google'
      AND NOT (folder_id = ANY (coalesce(p_folder_ids, '{}')));
    INSERT INTO source_folders (tenant_id, source, folder_id, chosen_by)
    SELECT DISTINCT tessera_tenant(), 'google', id, caller
    FROM unnest(coalesce(p_folder_ids, '{}')) AS want(id)
    ON CONFLICT DO NOTHING;

    INSERT INTO sync_requests (tenant_id, source, requested_by)
    VALUES (tessera_tenant(), 'google', caller)
    ON CONFLICT (tenant_id, source) WHERE finished_at IS NULL DO NOTHING;
    GET DIAGNOSTICS queued = ROW_COUNT;
    RETURN queued = 1;
END
$$;

REVOKE ALL ON FUNCTION tessera_admin_drive_folders(), tessera_admin_set_drive_folders(text[])
FROM PUBLIC;
GRANT EXECUTE ON FUNCTION tessera_admin_drive_folders(), tessera_admin_set_drive_folders(text[])
TO tessera_app;
