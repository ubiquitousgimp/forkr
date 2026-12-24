-- Household swipes: UNIQUE(user_id, recipe_id, session_id) is inert for NULL session_id.
DELETE FROM swipes WHERE id NOT IN (SELECT max(id) FROM swipes WHERE session_id IS NULL GROUP BY user_id, recipe_id) AND session_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_swipes_household ON swipes(user_id, recipe_id) WHERE session_id IS NULL;
CREATE INDEX IF NOT EXISTS idx_recipe_notes_recipe ON recipe_notes(recipe_id);
CREATE INDEX IF NOT EXISTS idx_meal_plan_recipe ON meal_plan(recipe_id);
-- Deleting a recipe keeps plan history: the entry becomes a label with the old title.
CREATE TABLE meal_plan_new (
  id INTEGER PRIMARY KEY, week_start TEXT NOT NULL, day INTEGER NOT NULL CHECK (day BETWEEN 0 AND 6),
  slot TEXT NOT NULL DEFAULT 'dinner' CHECK (slot IN ('breakfast', 'lunch', 'dinner')),
  recipe_id INTEGER REFERENCES recipes(id) ON DELETE SET NULL, label TEXT, servings INTEGER,
  position INTEGER NOT NULL DEFAULT 0, created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now')), held INTEGER NOT NULL DEFAULT 0
);
INSERT INTO meal_plan_new SELECT id, week_start, day, slot, recipe_id, label, servings, position, created_by, created_at, held FROM meal_plan;
DROP TABLE meal_plan;
ALTER TABLE meal_plan_new RENAME TO meal_plan;
CREATE INDEX idx_meal_plan_week ON meal_plan(week_start, day, slot);
CREATE INDEX idx_meal_plan_recipe2 ON meal_plan(recipe_id);
