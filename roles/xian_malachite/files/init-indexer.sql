-- Only evaluated by the official PostgreSQL entrypoint on an empty volume.
\set ON_ERROR_STOP on
\set writer `cat /run/secrets/xian_bds`
\set reader `cat /run/secrets/xian_reader`
BEGIN;
CREATE ROLE xian LOGIN PASSWORD :'writer';
ALTER DATABASE xian OWNER TO xian;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO xian;
CREATE ROLE xian_graphql LOGIN NOINHERIT PASSWORD :'reader';
ALTER ROLE xian_graphql SET statement_timeout = '10s';
ALTER ROLE xian_graphql SET idle_in_transaction_session_timeout = '10s';
GRANT USAGE ON SCHEMA public TO xian_graphql;
ALTER DEFAULT PRIVILEGES FOR ROLE xian IN SCHEMA public GRANT SELECT ON TABLES TO xian_graphql;
COMMIT;
