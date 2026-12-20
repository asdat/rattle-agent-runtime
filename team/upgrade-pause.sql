-- Run once with all replicas offline, after backing up the rc.1 database.
BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE rattle_workflow ADD COLUMN paused boolean NOT NULL DEFAULT false;
ALTER TABLE rattle_event DROP CONSTRAINT rattle_event_kind_check,
    ADD CONSTRAINT rattle_event_kind_check CHECK
    (kind IN ('grant','deny','approve','unknown','success','failure','recover','pause','resume'));
COMMIT;
