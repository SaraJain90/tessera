-- Server-side sync: scheduled crawls, "Sync now", and the logins they need
-- (docs/decisions/0013). Safe to run again: `make migrate F=007_sync.sql`.

-- What the last attempt did, for the admin page. last_success_at already exists (0012).
ALTER TABLE sync_cursors
    ADD COLUMN IF NOT EXISTS last_attempt_at timestamptz,
    -- Why the last attempt failed, in words an admin can act on. NULL after a success.
    ADD COLUMN IF NOT EXISTS last_error text,
    -- A success that left something out, like a member whose Notion login expired.
    ADD COLUMN IF NOT EXISTS notice text;

-- Refresh tokens the worker keeps current. Notion rotates them on every use, so the worker must
-- save each new one. Encrypted with TESSERA_SECRETS_KEY, which only the worker has. No grant to
-- the API role: it can neither read nor write these.
CREATE TABLE IF NOT EXISTS connector_secrets (
    tenant_id   uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    name        text NOT NULL,
    value       bytea NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, name)
);

CREATE TABLE IF NOT EXISTS sync_requests (
    id            bigserial PRIMARY KEY,
    tenant_id     uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    source        text NOT NULL CHECK (source IN ('google', 'notion')),
    requested_by  uuid REFERENCES users(id) ON DELETE SET NULL,
    requested_at  timestamptz NOT NULL DEFAULT now(),
    started_at    timestamptz,
    finished_at   timestamptz
);
-- Pressing "Sync now" twice queues one sync, not two.
CREATE UNIQUE INDEX IF NOT EXISTS sync_requests_one_open
    ON sync_requests (tenant_id, source) WHERE finished_at IS NULL;

-- Returns false when a sync for this source is already queued or running.
CREATE OR REPLACE FUNCTION tessera_admin_request_sync(p_source text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    caller uuid;
    queued int;
BEGIN
    caller := tessera_admin_caller();
    IF p_source NOT IN ('google', 'notion') THEN
        RAISE EXCEPTION 'this source cannot be synced from the site'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    INSERT INTO sync_requests (tenant_id, source, requested_by)
    VALUES (tessera_tenant(), p_source, caller)
    ON CONFLICT (tenant_id, source) WHERE finished_at IS NULL DO NOTHING;
    GET DIAGNOSTICS queued = ROW_COUNT;
    RETURN queued = 1;
END
$$;

-- The overview gains each source's sync state. The return type changes, so drop and recreate.
DROP FUNCTION IF EXISTS tessera_admin_sources();
CREATE FUNCTION tessera_admin_sources()
RETURNS TABLE (
    source text, documents bigint, chunks bigint, last_synced timestamptz,
    last_attempt timestamptz, last_error text, notice text, sync_pending boolean
)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public AS $$
BEGIN
    PERFORM tessera_admin_caller();
    RETURN QUERY
        WITH counts AS (
            SELECT d.source, count(DISTINCT d.id) AS documents, count(c.id) AS chunks
            FROM documents d
            LEFT JOIN chunks c ON c.doc_id = d.id
            WHERE d.tenant_id = tessera_tenant() AND d.deleted_at IS NULL
            GROUP BY d.source
        ),
        -- A source that has never saved a document still shows, if it was ever synced.
        known AS (
            SELECT k.source FROM counts k
            UNION
            SELECT s.source FROM sync_cursors s WHERE s.tenant_id = tessera_tenant()
        )
        SELECT n.source,
               coalesce(k.documents, 0),
               coalesce(k.chunks, 0),
               s.last_success_at,
               s.last_attempt_at,
               s.last_error,
               s.notice,
               EXISTS (
                   SELECT 1 FROM sync_requests r
                   WHERE r.tenant_id = tessera_tenant() AND r.source = n.source
                     AND r.finished_at IS NULL
               )
        FROM known n
        LEFT JOIN counts k ON k.source = n.source
        LEFT JOIN sync_cursors s ON s.tenant_id = tessera_tenant() AND s.source = n.source
        ORDER BY n.source;
END
$$;

REVOKE ALL ON FUNCTION tessera_admin_request_sync(text), tessera_admin_sources() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION tessera_admin_request_sync(text), tessera_admin_sources()
TO tessera_app;
