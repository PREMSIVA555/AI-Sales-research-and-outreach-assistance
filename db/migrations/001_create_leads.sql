CREATE TABLE IF NOT EXISTS leads (
    id TEXT PRIMARY KEY,
    company TEXT NOT NULL CHECK (btrim(company) <> ''),
    website TEXT,
    contact_name TEXT,
    contact_email TEXT,
    industry TEXT,
    employee_count INTEGER CHECK (employee_count >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);