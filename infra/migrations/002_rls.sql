-- Row Level Security: the database enforces access a second time (docs/decisions/0004).
-- acl.principals.set_scope sets tessera.tenant_id and tessera.principals per transaction.
-- Missing settings resolve to NULL and '{}', so a request that forgot set_scope sees nothing.
-- RLS doesn't apply to the owner role, which the worker uses to write the index.

CREATE FUNCTION tessera_tenant() RETURNS uuid LANGUAGE sql STABLE AS $$
    SELECT nullif(current_setting('tessera.tenant_id', true), '')::uuid
$$;

CREATE FUNCTION tessera_principals() RETURNS text[] LANGUAGE sql STABLE AS $$
    SELECT coalesce(nullif(current_setting('tessera.principals', true), ''), '{}')::text[]
$$;

ALTER TABLE chunks    ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE doc_acl   ENABLE ROW LEVEL SECURITY;

CREATE POLICY chunks_visible ON chunks FOR SELECT TO tessera_app
    USING (tenant_id = tessera_tenant() AND principals && tessera_principals());

CREATE POLICY doc_acl_visible ON doc_acl FOR SELECT TO tessera_app
    USING (tenant_id = tessera_tenant() AND principal = ANY (tessera_principals()));

-- The subquery runs under doc_acl_visible, so it only finds the caller's own grants.
CREATE POLICY documents_visible ON documents FOR SELECT TO tessera_app
    USING (
        tenant_id = tessera_tenant()
        AND deleted_at IS NULL
        AND EXISTS (SELECT 1 FROM doc_acl a WHERE a.doc_id = documents.id)
    );

-- The API reads, logs and enqueues webhook events. It never writes the index or ACLs.
-- query_log and feedback are insert-only: they have no RLS, and queries are sensitive.
GRANT SELECT ON tenants, users, groups, group_members, documents, doc_acl, chunks TO tessera_app;
GRANT INSERT ON query_log, feedback, change_events TO tessera_app;
GRANT USAGE ON SEQUENCE change_events_id_seq TO tessera_app;
