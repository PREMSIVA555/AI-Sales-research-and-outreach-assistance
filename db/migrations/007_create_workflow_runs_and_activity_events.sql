CREATE TABLE IF NOT EXISTS workflow_runs (
    thread_id TEXT PRIMARY KEY,
    lead_id TEXT NOT NULL REFERENCES leads(id),
    draft_id UUID REFERENCES outreach_drafts(id),
    question TEXT,
    status TEXT NOT NULL,
    research_summary TEXT,
    fit_json JSONB,
    error TEXT,
    trace_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_workflow_runs_lead_created
    ON workflow_runs (lead_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_workflow_runs_status_updated
    ON workflow_runs (status, updated_at DESC);

CREATE TABLE IF NOT EXISTS activity_events (
    id BIGSERIAL PRIMARY KEY,
    thread_id TEXT,
    draft_id UUID,
    lead_id TEXT,
    event_type TEXT NOT NULL,
    level TEXT NOT NULL DEFAULT 'info' CHECK (level IN ('info', 'warn', 'error')),
    message TEXT NOT NULL,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_activity_events_created
    ON activity_events (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_activity_events_thread_created
    ON activity_events (thread_id, created_at ASC)
    WHERE thread_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_activity_events_level_created
    ON activity_events (level, created_at DESC);
