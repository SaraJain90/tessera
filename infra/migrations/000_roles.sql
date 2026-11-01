-- Database roles.
--
--   owner role (whoever runs migrations, e.g. "tessera")  owns the tables, used by the worker
--   tessera_app                                            used by the API. Not a superuser,
--                                                          cannot bypass Row Level Security
--
-- The password below is for local development only.
-- In production: ALTER ROLE tessera_app PASSWORD '<secret>';

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tessera_app') THEN
        CREATE ROLE tessera_app LOGIN PASSWORD 'tessera_app' NOSUPERUSER NOBYPASSRLS;
    END IF;
END
$$;
