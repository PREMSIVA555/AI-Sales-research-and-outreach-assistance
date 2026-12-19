CREATE TABLE IF NOT EXISTS approval_decisions (
    draft_id UUID PRIMARY KEY REFERENCES outreach_drafts(id),
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'rejected')),
    decided_at TIMESTAMPTZ NOT NULL DEFAULT now()
);