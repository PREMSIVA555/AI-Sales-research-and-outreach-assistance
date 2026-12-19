CREATE TABLE IF NOT EXISTS outbox_messages (
    draft_id UUID PRIMARY KEY REFERENCES approval_decisions(draft_id),
    lead_id TEXT NOT NULL REFERENCES leads(id),
    recipient TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'sent', 'failed')),
    queued_at TIMESTAMPTZ NOT NULL DEFAULT now()
);