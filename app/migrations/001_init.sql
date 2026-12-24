-- Forkr v1 schema. Sessions (v2) are additive: every swipe already carries a nullable session_id.

CREATE TABLE users (
  id           INTEGER PRIMARY KEY,
  name         TEXT NOT NULL UNIQUE,
  emoji        TEXT,
  color        TEXT,
  is_household INTEGER NOT NULL DEFAULT 1,      -- 0 for v2 session guests
  created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE user_emails (                      -- Cloudflare Access identity -> profile
  email   TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE recipes (
  id                INTEGER PRIMARY KEY,
  source_url        TEXT UNIQUE,                 -- canonical dedupe key; NULL for manual recipes
  source_site       TEXT,
  title             TEXT NOT NULL,
  description       TEXT,
  author            TEXT,
  image_path        TEXT,                        -- relative to images dir: "<id>/card.webp" exists when set
  image_source_url  TEXT,
  prep_min          INTEGER,
  cook_min          INTEGER,
  total_min         INTEGER,
  yield_text        TEXT,
  servings          INTEGER,
  rating            REAL,
  rating_count      INTEGER,
  nutrition_json    TEXT,
  instructions_json TEXT NOT NULL DEFAULT '[]',  -- [{"heading": str|null, "text": str}]
  cuisine           TEXT,
  published_at      TEXT,
  added_by          INTEGER REFERENCES users(id) ON DELETE SET NULL,
  added_at          TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at        TEXT NOT NULL DEFAULT (datetime('now')),
  needs_review      INTEGER NOT NULL DEFAULT 0,
  archived          INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_recipes_rating ON recipes(rating DESC);
CREATE INDEX idx_recipes_added ON recipes(added_at DESC);
CREATE INDEX idx_recipes_total ON recipes(total_min);

CREATE TABLE recipe_ingredients (
  id           INTEGER PRIMARY KEY,
  recipe_id    INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
  position     INTEGER NOT NULL,
  raw_text     TEXT NOT NULL,
  qty          REAL,                             -- primary amount (first parsed amount)
  qty_max      REAL,                             -- upper bound when the line is a range
  unit         TEXT,                             -- normalised singular unit name, or NULL
  item         TEXT,                             -- parsed ingredient name (first name)
  size         TEXT,                             -- 'large', 'small' etc. (display only)
  prep         TEXT,
  note         TEXT,
  amounts_json TEXT,                             -- all parsed amounts, for "1 can (28 oz)" style lines
  group_name   TEXT
);
CREATE INDEX idx_ingredients_recipe ON recipe_ingredients(recipe_id, position);

CREATE TABLE tags (
  id   INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL DEFAULT 'keyword'           -- category | keyword | user
);
CREATE TABLE recipe_tags (
  recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
  tag_id    INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
  PRIMARY KEY (recipe_id, tag_id)
);
CREATE INDEX idx_recipe_tags_tag ON recipe_tags(tag_id);

-- Full-text search, maintained by app code (services/recipes.py reindex()).
CREATE VIRTUAL TABLE recipe_search USING fts5(
  recipe_id UNINDEXED, title, description, author, ingredients, tags,
  tokenize = 'unicode61 remove_diacritics 2'
);

CREATE TABLE recipe_notes (
  id         INTEGER PRIMARY KEY,
  recipe_id  INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
  user_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
  body       TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE swipes (
  id         INTEGER PRIMARY KEY,
  user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  recipe_id  INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
  session_id INTEGER,                            -- NULL = household; v2 sessions use this
  direction  TEXT NOT NULL CHECK (direction IN ('like', 'pass', 'super')),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (user_id, recipe_id, session_id)
);
CREATE INDEX idx_swipes_recipe ON swipes(recipe_id, direction);

CREATE TABLE meal_plan (
  id         INTEGER PRIMARY KEY,
  week_start TEXT NOT NULL,                      -- ISO date of the Monday
  day        INTEGER NOT NULL CHECK (day BETWEEN 0 AND 6),
  slot       TEXT NOT NULL DEFAULT 'dinner' CHECK (slot IN ('breakfast', 'lunch', 'dinner')),
  recipe_id  INTEGER REFERENCES recipes(id) ON DELETE CASCADE,
  label      TEXT,                               -- "Leftovers", "Eat out" when recipe_id is NULL
  servings   INTEGER,
  position   INTEGER NOT NULL DEFAULT 0,
  created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX idx_meal_plan_week ON meal_plan(week_start, day, slot);

CREATE TABLE grocery_lists (
  id         INTEGER PRIMARY KEY,
  week_start TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  generated_at TEXT
);
CREATE TABLE grocery_items (
  id                  INTEGER PRIMARY KEY,
  list_id             INTEGER NOT NULL REFERENCES grocery_lists(id) ON DELETE CASCADE,
  item                TEXT NOT NULL,
  qty                 REAL,
  unit                TEXT,
  display             TEXT,                      -- pre-rendered "2 cups + 1 tbsp"
  section             TEXT NOT NULL DEFAULT 'other',
  checked             INTEGER NOT NULL DEFAULT 0,
  manual              INTEGER NOT NULL DEFAULT 0,
  sources_json        TEXT,                      -- [{recipe_id, title, raw_text}]
  position            INTEGER NOT NULL DEFAULT 0,
  updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX idx_grocery_items_list ON grocery_items(list_id, section, position);

CREATE TABLE pantry_staples (                    -- "always have": hidden from generated lists
  id           INTEGER PRIMARY KEY,
  item_pattern TEXT NOT NULL UNIQUE,
  active       INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE section_overrides (                 -- user-chosen store section per item name
  item    TEXT PRIMARY KEY,
  section TEXT NOT NULL
);

CREATE TABLE import_jobs (
  id         INTEGER PRIMARY KEY,
  url        TEXT NOT NULL,
  status     TEXT NOT NULL DEFAULT 'pending',
  error      TEXT,
  recipe_id  INTEGER REFERENCES recipes(id) ON DELETE SET NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
INSERT INTO settings (key, value) VALUES
  ('slots', '["dinner"]'),
  ('pass_expiry_days', '90'),
  ('week_start_dow', '0');
