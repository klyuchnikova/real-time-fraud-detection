CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE adventures (
    id text NOT NULL,
    revision integer NOT NULL,
    document jsonb NOT NULL,
    PRIMARY KEY (id, revision)
);
CREATE TABLE runs (
    id uuid PRIMARY KEY,
    adventure text NOT NULL,
    revision integer NOT NULL,
    version integer NOT NULL DEFAULT 0,
    state jsonb NOT NULL,
    FOREIGN KEY (adventure, revision) REFERENCES adventures
);
CREATE TABLE turns (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs,
    seq bigint GENERATED ALWAYS AS IDENTITY,
    base_version integer NOT NULL,
    input jsonb NOT NULL,
    status text NOT NULL CHECK (status IN ('queued','answered','clarify','proposed','cancelled','stale','applied','narrated','failed')),
    proposal jsonb,
    outcome jsonb,
    reply jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX turns_history ON turns(run_id, seq);
CREATE TABLE chunks (
    adventure text NOT NULL,
    revision integer NOT NULL,
    chunk_id text NOT NULL,
    scene text,
    requires text[] NOT NULL,
    body text NOT NULL,
    embedding vector(384) NOT NULL,
    PRIMARY KEY (adventure, revision, chunk_id),
    FOREIGN KEY (adventure, revision) REFERENCES adventures
);
CREATE TABLE outbox (
    id uuid PRIMARY KEY,
    turn_id uuid NOT NULL REFERENCES turns,
    kind text NOT NULL CHECK (kind IN ('answer','interpret','narrate')),
    traceparent text,
    published_at timestamptz,
    UNIQUE (turn_id, kind)
);
CREATE TABLE requests (
    key uuid PRIMARY KEY,
    fingerprint text NOT NULL,
    http_status integer NOT NULL,
    response jsonb NOT NULL
);
