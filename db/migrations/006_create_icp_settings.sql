CREATE TABLE IF NOT EXISTS icp_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    industry TEXT NOT NULL CHECK (btrim(industry) <> ''),
    min_employees INTEGER NOT NULL CHECK (min_employees >= 0),
    max_employees INTEGER NOT NULL CHECK (max_employees >= min_employees),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO icp_settings (id, industry, min_employees, max_employees)
VALUES (1, 'B2B software', 10, 200)
ON CONFLICT (id) DO NOTHING;
