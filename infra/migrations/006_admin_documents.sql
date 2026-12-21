-- Admins see each indexed document's title and who can open it, never its text
-- (docs/decisions/0012, updated). Safe to run again: `make migrate F=006_admin_documents.sql`.

CREATE OR REPLACE FUNCTION tessera_admin_documents(p_source text)
RETURNS TABLE (doc_id uuid, title text, url text, updated_at timestamptz, access text[])
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public AS $$
BEGIN
    PERFORM tessera_admin_caller();
    RETURN QUERY
        SELECT d.id, d.title, d.url, d.updated_at,
               -- Each grant in words. A principal that names nobody we know is left out.
               coalesce(
                   array_agg(
                       CASE
                           WHEN a.principal = 'anyone' THEN 'Everyone in the community'
                           WHEN a.principal LIKE 'domain:%'
                               THEN 'Anyone at ' || substr(a.principal, 8)
                           WHEN u.email IS NOT NULL THEN u.email
                           WHEN g.name IS NOT NULL THEN g.name || ' (group)'
                       END
                       ORDER BY a.principal
                   ) FILTER (WHERE a.principal = 'anyone' OR a.principal LIKE 'domain:%'
                             OR u.email IS NOT NULL OR g.name IS NOT NULL),
                   '{}'
               )
        FROM documents d
        LEFT JOIN doc_acl a ON a.doc_id = d.id
        LEFT JOIN users u ON a.principal = 'user:' || u.id AND u.tenant_id = d.tenant_id
        LEFT JOIN groups g ON a.principal = 'group:' || g.id AND g.tenant_id = d.tenant_id
        WHERE d.tenant_id = tessera_tenant() AND d.source = p_source AND d.deleted_at IS NULL
        GROUP BY d.id
        ORDER BY lower(d.title);
END
$$;

REVOKE ALL ON FUNCTION tessera_admin_documents(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION tessera_admin_documents(text) TO tessera_app;

