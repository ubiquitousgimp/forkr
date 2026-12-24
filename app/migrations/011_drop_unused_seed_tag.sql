-- 'non nyt' was added automatically by an early version. Keep it where recipes use it; drop it where none do.
DELETE FROM tags WHERE name = 'non nyt' AND id NOT IN (SELECT tag_id FROM recipe_tags);
