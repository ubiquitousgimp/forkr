-- Per-dish "hold": a planned entry whose ingredients should stay off the grocery list for now.
ALTER TABLE meal_plan ADD COLUMN held INTEGER NOT NULL DEFAULT 0;
