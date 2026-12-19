CREATE TABLE IF NOT EXISTS lead_sets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL CHECK (btrim(name) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS lead_set_members (
    lead_set_id UUID NOT NULL REFERENCES lead_sets(id) ON DELETE CASCADE,
    lead_id TEXT NOT NULL REFERENCES leads(id),
    added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (lead_set_id, lead_id)
);