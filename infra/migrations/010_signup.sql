-- Sign-up: anyone with a Google account can create a community and become its admin
-- (docs/decisions/0015). Safe to run again: `make migrate F=010_signup.sql`.

-- Communities made through the site. The site serves these on top of TESSERA_TENANT_IDS, so a
-- new community works without anyone editing the server's settings.
ALTER TABLE tenants
    ADD COLUMN IF NOT EXISTS self_serve boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS created_by_email text;

-- Proof that Google just verified an email that belongs to no community yet. Short-lived and,
-- like sessions, only a SHA-256 hash of the cookie is stored. The API can add tickets, but
-- reading and using one goes through the functions below.
CREATE TABLE IF NOT EXISTS signup_tickets (
    token_hash        bytea PRIMARY KEY,
    email             text NOT NULL,
    signed_in_domain  text,
    expires_at        timestamptz NOT NULL
);
GRANT INSERT ON signup_tickets TO tessera_app;

-- The email a live ticket was issued for, or NULL.
CREATE OR REPLACE FUNCTION tessera_signup_email(p_token_hash bytea) RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT email FROM signup_tickets WHERE token_hash = p_token_hash AND expires_at > now();
$$;

-- Uses up the ticket, creates the community and its first admin, and returns them with the
-- domain Google verified, for the new session. Each email may create at most 3 communities.
CREATE OR REPLACE FUNCTION tessera_signup_create_community(p_token_hash bytea, p_name text)
RETURNS TABLE (tenant_id uuid, user_id uuid, signed_in_domain text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    ticket signup_tickets;
    clean text := btrim(regexp_replace(coalesce(p_name, ''), '\s+', ' ', 'g'));
    new_tenant uuid;
    new_user uuid;
BEGIN
    DELETE FROM signup_tickets t WHERE t.token_hash = p_token_hash AND t.expires_at > now()
    RETURNING * INTO ticket;
    IF ticket.email IS NULL THEN
        RAISE EXCEPTION 'sign-up expired, sign in again'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF length(clean) < 2 OR length(clean) > 60 THEN
        RAISE EXCEPTION 'a community name needs 2 to 60 characters'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF (SELECT count(*) FROM tenants WHERE created_by_email = ticket.email) >= 3 THEN
        RAISE EXCEPTION 'you have already created 3 communities'
            USING ERRCODE = 'check_violation';
    END IF;

    INSERT INTO tenants (name, self_serve, created_by_email)
    VALUES (clean, true, ticket.email)
    RETURNING id INTO new_tenant;
    -- Google proved the account at sign-in, so the creator starts as joined, not invited.
    INSERT INTO users (tenant_id, email, is_admin, last_signed_in_at)
    VALUES (new_tenant, ticket.email, true, now())
    RETURNING id INTO new_user;

    -- Old tickets have no further use.
    DELETE FROM signup_tickets t WHERE t.expires_at <= now();
    RETURN QUERY SELECT new_tenant, new_user, ticket.signed_in_domain;
END
$$;

REVOKE ALL ON FUNCTION tessera_signup_email(bytea), tessera_signup_create_community(bytea, text)
FROM PUBLIC;
GRANT EXECUTE ON FUNCTION tessera_signup_email(bytea), tessera_signup_create_community(bytea, text)
TO tessera_app;
