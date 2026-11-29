-- Database roles for the commerce platform.
--
--   commerce_migrator : owns the schema, runs migrations (NOT superuser)
--   commerce_app      : used by the API / workers; DML only, NO BYPASSRLS
--
-- RLS is FORCEd on tenant tables, so even the owner is subject to policies.
-- Passwords come from psql variables, e.g.:
--   psql -v migrator_password=... -v app_password=... -f 01-roles.sql
\set ON_ERROR_STOP on

SELECT format('CREATE ROLE commerce_migrator LOGIN NOSUPERUSER NOBYPASSRLS CREATEDB PASSWORD %L', :'migrator_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'commerce_migrator') \gexec

SELECT format('CREATE ROLE commerce_app LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB PASSWORD %L', :'app_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'commerce_app') \gexec

SELECT 'CREATE DATABASE commerce OWNER commerce_migrator'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'commerce') \gexec

\connect commerce
REVOKE ALL ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO commerce_migrator;
GRANT USAGE ON SCHEMA public TO commerce_app;
ALTER DEFAULT PRIVILEGES FOR ROLE commerce_migrator IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO commerce_app;
ALTER DEFAULT PRIVILEGES FOR ROLE commerce_migrator IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO commerce_app;
ALTER DEFAULT PRIVILEGES FOR ROLE commerce_migrator IN SCHEMA public
  GRANT EXECUTE ON FUNCTIONS TO commerce_app;
