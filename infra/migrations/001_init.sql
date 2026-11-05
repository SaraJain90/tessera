-- Core schema. Documents, chunks, ACLs and the change queue share one database so a permission
-- change and a search read the same rows in the same transaction (docs/decisions/0002).

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE tenants (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text NOT NULL,
    -- Only these domains can produce a domain:<d> principal, and only from a verified sign-in
    -- (docs/decisions/0005).
    domains     text[] NOT NULL DEFAULT '{}',
    link_shared_visibility text NOT NULL DEFAULT 'explicit_only'
        CHECK (link_shared_visibility IN ('explicit_only', 'tenant')),
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE users (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id   uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    -- UNIQUE is case-sensitive. Mixed case could create two users for one person.
    email       text NOT NULL CHECK (email = lower(email)),
    google_id   text,
    notion_id   text,
    slack_id    text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, email)
);

CREATE TABLE groups (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id    uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    source       text NOT NULL CHECK (source IN ('google', 'notion', 'slack')),
    external_id  text NOT NULL,
    name         text NOT NULL,
    UNIQUE (tenant_id, source, external_id)
);

CREATE TABLE group_members (
    group_id  uuid NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    user_id   uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (group_id, user_id)
);

CREATE TABLE documents (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id     uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    source        text NOT NULL CHECK (source IN ('google', 'notion', 'slack')),
    external_id   text NOT NULL,
    title         text NOT NULL DEFAULT '',
    url           text,
    parent_ids    text[] NOT NULL DEFAULT '{}',
    content_hash  text,
    updated_at    timestamptz,
    -- Tombstone for the sweep. The worker deletes a document's chunks when it sets this.
    deleted_at    timestamptz,
    UNIQUE (tenant_id, source, external_id),
    -- Target for the composite foreign keys below.
    UNIQUE (id, tenant_id)
);
CREATE INDEX documents_parent_ids_idx ON documents USING gin (parent_ids);

-- Source of truth for access. principal: 'user:<uuid>' | 'group:<uuid>' | 'domain:<d>' | 'anyone'
CREATE TABLE doc_acl (
    doc_id          uuid NOT NULL,
    -- Needed by RLS: 'anyone' and 'domain:' principals would otherwise match across tenants.
    tenant_id       uuid NOT NULL,
    principal       text NOT NULL,
    inherited_from  text,
    PRIMARY KEY (doc_id, principal),
    FOREIGN KEY (doc_id, tenant_id) REFERENCES documents(id, tenant_id) ON DELETE CASCADE
);

CREATE TABLE chunks (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    doc_id       uuid NOT NULL,
    -- Composite FK: a chunk can never claim a different tenant than its document, which matters
    -- because the RLS policy trusts this column.
    tenant_id    uuid NOT NULL,
    ord          int  NOT NULL,
    text         text NOT NULL,
    -- Not unique: the same text ("TBD", a footer) can appear twice in one document.
    span_hash    text NOT NULL,
    embedding    vector(1024),
    tsv          tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED,
    -- Empty means nobody can see the chunk.
    principals   text[] NOT NULL DEFAULT '{}',
    acl_version  int NOT NULL DEFAULT 0,
    UNIQUE (doc_id, ord),
    FOREIGN KEY (doc_id, tenant_id) REFERENCES documents(id, tenant_id) ON DELETE CASCADE
);
CREATE INDEX chunks_principals_idx ON chunks USING gin (principals);
CREATE INDEX chunks_tsv_idx        ON chunks USING gin (tsv);
CREATE INDEX chunks_embedding_idx  ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX chunks_tenant_idx     ON chunks (tenant_id);

CREATE TABLE sync_cursors (
    tenant_id        uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    source           text NOT NULL,
    cursor           text,
    last_success_at  timestamptz,
    PRIMARY KEY (tenant_id, source)
);

-- Work queue (docs/decisions/0003).
CREATE TABLE change_events (
    id            bigserial PRIMARY KEY,
    tenant_id     uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    source        text NOT NULL,
    kind          text NOT NULL CHECK (kind IN ('content', 'acl', 'delete', 'membership')),
    external_id   text NOT NULL,
    dedupe_key    text UNIQUE,
    -- Generated so no code path can enqueue a permission event behind content edits.
    priority      smallint GENERATED ALWAYS AS
                      (CASE WHEN kind = 'content' THEN 1 ELSE 0 END) STORED,
    attempts      int NOT NULL DEFAULT 0,
    last_error    text,
    not_before    timestamptz NOT NULL DEFAULT now(),
    received_at   timestamptz NOT NULL DEFAULT now(),
    processed_at  timestamptz
);
CREATE INDEX change_events_queue_idx ON change_events (priority, received_at)
    WHERE processed_at IS NULL;

CREATE FUNCTION notify_change_event() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_notify('tessera_changes', NEW.priority::text);
    RETURN NEW;
END
$$;
CREATE TRIGGER change_events_notify AFTER INSERT ON change_events
    FOR EACH ROW EXECUTE FUNCTION notify_change_event();

CREATE TABLE query_log (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id      uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    user_id        uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    query          text NOT NULL,
    route          text CHECK (route IN ('fast', 'agent')),
    latency_ms     int,
    cost_usd       numeric(10, 6),
    cited_doc_ids  uuid[] NOT NULL DEFAULT '{}',
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE feedback (
    query_id    uuid PRIMARY KEY REFERENCES query_log(id) ON DELETE CASCADE,
    verdict     text NOT NULL CHECK (verdict IN ('resolved', 'not_helpful')),
    note        text,
    created_at  timestamptz NOT NULL DEFAULT now()
);
