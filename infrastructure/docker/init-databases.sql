-- Local development only: one logical database + one NON-superuser login role per service
-- (database-per-service rule). Passwords are read from the container environment, never hardcoded.
-- Runs once from /docker-entrypoint-initdb.d as the postgres superuser.

\getenv identity_pw IDENTITY_DB_PASSWORD
\getenv inventory_pw INVENTORY_DB_PASSWORD
\getenv vault_pw VAULT_DB_PASSWORD
\getenv procurement_pw PROCUREMENT_DB_PASSWORD
\getenv operations_pw OPERATIONS_DB_PASSWORD
\getenv communication_pw COMMUNICATION_DB_PASSWORD
\getenv system_pw SYSTEM_DB_PASSWORD

CREATE ROLE identity_svc      LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD :'identity_pw';
CREATE ROLE inventory_svc     LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD :'inventory_pw';
CREATE ROLE vault_svc         LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD :'vault_pw';
CREATE ROLE procurement_svc   LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD :'procurement_pw';
CREATE ROLE operations_svc    LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD :'operations_pw';
CREATE ROLE communication_svc LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD :'communication_pw';
CREATE ROLE system_svc        LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD :'system_pw';

CREATE DATABASE identity_db      OWNER identity_svc;
CREATE DATABASE inventory_db     OWNER inventory_svc;
CREATE DATABASE vault_db         OWNER vault_svc;
CREATE DATABASE procurement_db   OWNER procurement_svc;
CREATE DATABASE operations_db    OWNER operations_svc;
CREATE DATABASE communication_db OWNER communication_svc;
CREATE DATABASE system_db        OWNER system_svc;

-- Each service database is its own Citus cluster (coordinator-only in dev).
\c identity_db
CREATE EXTENSION IF NOT EXISTS citus;
\c inventory_db
CREATE EXTENSION IF NOT EXISTS citus;
\c vault_db
CREATE EXTENSION IF NOT EXISTS citus;
\c procurement_db
CREATE EXTENSION IF NOT EXISTS citus;
\c operations_db
CREATE EXTENSION IF NOT EXISTS citus;
\c communication_db
CREATE EXTENSION IF NOT EXISTS citus;
\c system_db
CREATE EXTENSION IF NOT EXISTS citus;

-- myEye: read-only monitoring login for postgres-exporter and health checks (pg_monitor grants the
-- statistics views, nothing else). Existing volumes: run `make myeye-db-role` once.
-- Skipped (not an error) when MYEYE_PG_MONITOR_PASSWORD is not set.
\getenv myeye_monitor_pw MYEYE_PG_MONITOR_PASSWORD
\if :{?myeye_monitor_pw}
\else
\set myeye_monitor_pw ''
\endif
\c postgres
SELECT format('CREATE ROLE myeye_monitor LOGIN NOSUPERUSER NOBYPASSRLS CONNECTION LIMIT 5 PASSWORD %L', :'myeye_monitor_pw')
WHERE :'myeye_monitor_pw' <> '' AND NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'myeye_monitor') \gexec
SELECT 'GRANT pg_monitor TO myeye_monitor' WHERE EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'myeye_monitor') \gexec
-- Bounded footprint on myStock's database: at most 5 connections (above), no query longer than 5s,
-- no idle transaction held open.
SELECT 'ALTER ROLE myeye_monitor SET statement_timeout = ''5s''' WHERE EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'myeye_monitor') \gexec
SELECT 'ALTER ROLE myeye_monitor SET idle_in_transaction_session_timeout = ''10s''' WHERE EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'myeye_monitor') \gexec
