-- Recipes pulled from another household's Forkr remember where they came from ("upstream:<id>"),
-- so the browser can show "Added" and a second pull doesn't duplicate.
ALTER TABLE recipes ADD COLUMN origin TEXT;
CREATE INDEX idx_recipes_origin ON recipes(origin) WHERE origin IS NOT NULL;
