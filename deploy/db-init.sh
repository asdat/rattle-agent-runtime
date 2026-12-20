#!/bin/sh
set -eu
psql --set=ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv pass APP_PASSWORD
CREATE ROLE rattle_api LOGIN PASSWORD :'pass';
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
\i /opt/rattle/schema.sql
GRANT SELECT ON rattle_workflow, rattle_event TO rattle_api;
GRANT INSERT ON rattle_event TO rattle_api;
GRANT UPDATE(state,phase,cursor,paused) ON rattle_workflow TO rattle_api;
SQL
