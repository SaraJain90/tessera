-- Sign-in sessions (docs/decisions/0009). Only a SHA-256 hash of each cookie is stored, so a copy
-- of this table can't be used to sign in. Safe to run again: `make migrate F=003_sessions.sql`.

CREATE TABLE IF NOT EXISTS sessions (
    token_hash        bytea PRIMARY KEY,
    -- Removing a user ends every session they have.
    user_id           uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    -- Google's verified `hd` claim. load_identity still checks it against tenants.domains.
    signed_in_domain  text,
    created_at        timestamptz NOT NULL DEFAULT now(),
    expires_at        timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user_idx ON sessions (user_id);

-- The API signs users in and out, and nothing more: no UPDATE, and still no writes to indexed data.
GRANT SELECT, INSERT, DELETE ON sessions TO tessera_app;
