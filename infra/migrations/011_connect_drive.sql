-- Admins connect Google Drive from the site (docs/decisions/0016).
-- Safe to run again: `make migrate F=011_connect_drive.sql`.

-- Which account each community's source is connected with, for the admin page. `sealed` holds a
-- new login locked with the worker's public key, until the worker moves it into
-- connector_secrets and clears it. The API can't read this table, and couldn't open `sealed`
-- if it could.
CREATE TABLE IF NOT EXISTS source_connections (
    tenant_id      uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    source         text NOT NULL CHECK (source = 'google'),
    account_email  text NOT NULL,
    connected_by   uuid REFERENCES users(id) ON DELETE SET NULL,
    connected_at   timestamptz NOT NULL DEFAULT now(),
    sealed         bytea,
    PRIMARY KEY (tenant_id, source)
);

-- Saves a new login for the caller's community and queues a sync so it's used right away.
-- Connecting again replaces the old one. Returns whether a new sync was queued.
CREATE OR REPLACE FUNCTION tessera_admin_connect_source(
    p_source text, p_account_email text, p_sealed bytea
) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    caller uuid;
    queued int;
BEGIN
    caller := tessera_admin_caller();
    IF p_source <> 'google' THEN
        RAISE EXCEPTION 'this source cannot be connected from the site yet'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_sealed IS NULL OR length(p_sealed) < 32 THEN
        RAISE EXCEPTION 'no login to save' USING ERRCODE = 'invalid_parameter_value';
    END IF;
    INSERT INTO source_connections (tenant_id, source, account_email, connected_by, sealed)
    VALUES (tessera_tenant(), p_source, lower(p_account_email), caller, p_sealed)
    ON CONFLICT (tenant_id, source) DO UPDATE SET
        account_email = EXCLUDED.account_email,
        connected_by = EXCLUDED.connected_by,
        connected_at = now(),
        sealed = EXCLUDED.sealed;

    INSERT INTO sync_requests (tenant_id, source, requested_by)
    VALUES (tessera_tenant(), p_source, caller)
    ON CONFLICT (tenant_id, source) WHERE finished_at IS NULL DO NOTHING;
    GET DIAGNOSTICS queued = ROW_COUNT;
    RETURN queued = 1;
END
$$;

-- What the admin page shows: which account, since when. Never the login itself.
CREATE OR REPLACE FUNCTION tessera_admin_connections()
RETURNS TABLE (source text, account_email text, connected_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public AS $$
BEGIN
    PERFORM tessera_admin_caller();
    RETURN QUERY
        SELECT c.source, c.account_email, c.connected_at FROM source_connections c
        WHERE c.tenant_id = tessera_tenant()
        ORDER BY c.source;
END
$$;

REVOKE ALL ON FUNCTION tessera_admin_connect_source(text, text, bytea), tessera_admin_connections()
FROM PUBLIC;
GRANT EXECUTE ON FUNCTION tessera_admin_connect_source(text, text, bytea), tessera_admin_connections()
TO tessera_app;
