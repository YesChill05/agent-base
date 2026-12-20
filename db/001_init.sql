CREATE TABLE IF NOT EXISTS sessions (
    id uuid PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    config_version text NOT NULL,
    snapshot jsonb
);
CREATE TABLE IF NOT EXISTS messages (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    seq bigint NOT NULL CHECK (seq > 0),
    role text NOT NULL CHECK (role IN ('user','assistant')),
    content text NOT NULL,
    status text NOT NULL CHECK (status IN ('pending','done','interrupted','error')),
    request_id uuid NOT NULL,
    UNIQUE (session_id, seq),
    UNIQUE (session_id, request_id, role)
);
CREATE INDEX IF NOT EXISTS sessions_recent ON sessions(updated_at DESC);
