ALTER TABLE icp_settings
    ADD COLUMN IF NOT EXISTS description TEXT NOT NULL DEFAULT '';

UPDATE icp_settings
SET description = 'B2B software companies with 10 to 200 employees. Ideal buyers are founders, CEOs, CTOs, or technical leaders who may benefit from AI engineering or automation.'
WHERE id = 1
  AND btrim(description) = '';
