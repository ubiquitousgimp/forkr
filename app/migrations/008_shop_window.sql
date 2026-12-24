-- The grocery list covers a window of days (from_day..to_day, Monday = 0), not the whole week:
-- the household shops almost daily, so past days drop off and shared ingredients (ginger) stop
-- being merged across dishes you've already cooked.
ALTER TABLE grocery_lists ADD COLUMN from_day INTEGER;
ALTER TABLE grocery_lists ADD COLUMN to_day INTEGER;
