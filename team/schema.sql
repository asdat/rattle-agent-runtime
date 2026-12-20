CREATE TABLE IF NOT EXISTS rattle_workflow (
    name text PRIMARY KEY,
    manifest jsonb NOT NULL,
    command jsonb,
    paused boolean NOT NULL DEFAULT false,
    state jsonb NOT NULL,
    phase text NOT NULL CHECK (phase IN ('idle','pending','unknown')),
    cursor bigint NOT NULL DEFAULT 0 CHECK (cursor >= 0)
);

CREATE TABLE IF NOT EXISTS rattle_event (
    workflow text NOT NULL REFERENCES rattle_workflow(name),
    seq bigint NOT NULL CHECK (seq > 0),
    kind text NOT NULL CHECK (kind IN ('grant','deny','approve','unknown','success','failure','recover','pause','resume')),
    ticket text NOT NULL,
    caller text NOT NULL,
    tick bigint NOT NULL,
    blocked jsonb NOT NULL,
    snapshot jsonb NOT NULL,
    PRIMARY KEY (workflow, seq)
);
CREATE UNIQUE INDEX IF NOT EXISTS rattle_once ON rattle_event(workflow,ticket,kind)
    WHERE kind IN ('approve','grant','unknown','success','failure');
