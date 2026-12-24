-- Umbrella tag for every recipe not from NYT Cooking (applied automatically on save from now on).
INSERT OR IGNORE INTO tags (name, kind) VALUES ('non nyt', 'user');
INSERT OR IGNORE INTO recipe_tags (recipe_id, tag_id)
  SELECT r.id, (SELECT id FROM tags WHERE name = 'non nyt') FROM recipes r
  WHERE r.source_site IS NULL OR r.source_site != 'cooking.nytimes.com';
