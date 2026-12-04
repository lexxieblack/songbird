-- Run once as a superuser, against the songbird database, before the first deploy.
--   songbird_migrator owns the database and tables and runs migrations.
--   songbird_app gets DML only, so a bug cannot DROP TABLE in production.
--
-- Adjust the database name and passwords for the host (Pi and MacBook both).

REVOKE CREATE ON SCHEMA public FROM PUBLIC;

CREATE ROLE songbird_migrator LOGIN PASSWORD 'change-me';
CREATE ROLE songbird_app      LOGIN PASSWORD 'change-me';

ALTER DATABASE songbird OWNER TO songbird_migrator;

GRANT USAGE ON SCHEMA public TO songbird_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO songbird_app;

-- Future tables created by the migrator are automatically usable by the app.
ALTER DEFAULT PRIVILEGES FOR ROLE songbird_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO songbird_app;

-- A leaked transaction should fail instead of pinning a pool connection.
ALTER ROLE songbird_app      SET statement_timeout = '30s';
ALTER ROLE songbird_app      SET idle_in_transaction_session_timeout = '60s';
ALTER ROLE songbird_migrator SET lock_timeout = '10s';
