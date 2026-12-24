-- "Also buy" items attached to a recipe (serve-with sides like rice or bread that the source
-- recipe doesn't list). Kept separate from recipe_ingredients so editing the recipe never wipes them.
CREATE TABLE recipe_extras (
  id           INTEGER PRIMARY KEY,
  recipe_id    INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
  raw_text     TEXT NOT NULL,
  qty          REAL,
  qty_max      REAL,
  unit         TEXT,
  item         TEXT,
  size         TEXT,
  prep         TEXT,
  note         TEXT,
  amounts_json TEXT,
  added_by     INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX idx_recipe_extras_recipe ON recipe_extras(recipe_id);
