ALTER TABLE outbox_messages
    DROP CONSTRAINT IF EXISTS outbox_messages_status_check;

ALTER TABLE outbox_messages
    ADD CONSTRAINT outbox_messages_status_check
    CHECK (status IN ('queued', 'sending', 'sent', 'dry_run', 'failed'));

ALTER TABLE outbox_messages
    ADD COLUMN IF NOT EXISTS attempts INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS last_error TEXT,
    ADD COLUMN IF NOT EXISTS delivery_mode TEXT,
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ADD COLUMN IF NOT EXISTS sent_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_outbox_messages_status_queued
    ON outbox_messages (status, queued_at ASC);

ALTER TABLE outreach_drafts
    ADD COLUMN IF NOT EXISTS research_summary TEXT,
    ADD COLUMN IF NOT EXISTS cited_source_ids TEXT[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS fit_json JSONB;
