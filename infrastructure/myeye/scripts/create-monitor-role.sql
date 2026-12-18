-- Creates (or re-passwords) the myEye monitoring role on an existing PostgreSQL / Citus.
--   psql -v pw="$MYEYE_PG_MONITOR_PASSWORD" -f create-monitor-role.sql
SELECT format('CREATE ROLE myeye_monitor LOGIN NOSUPERUSER NOBYPASSRLS CONNECTION LIMIT 5 PASSWORD %L', :'pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'myeye_monitor') \gexec
SELECT format('ALTER ROLE myeye_monitor PASSWORD %L', :'pw') \gexec
GRANT pg_monitor TO myeye_monitor;
ALTER ROLE myeye_monitor CONNECTION LIMIT 5;
ALTER ROLE myeye_monitor SET statement_timeout = '5s';
ALTER ROLE myeye_monitor SET idle_in_transaction_session_timeout = '10s';
