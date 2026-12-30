-- Phase 2: immutable planner evidence, no change to original assets.
PRAGMA foreign_keys=ON;
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS editing_plan (
 id TEXT PRIMARY KEY, source_sha TEXT NOT NULL REFERENCES crawler_assets(sha256),
 input_sha TEXT NOT NULL, request_text TEXT NOT NULL, model_id TEXT NOT NULL,
 model_digest TEXT NOT NULL, skill_digest TEXT NOT NULL, context_json TEXT NOT NULL CHECK(json_valid(context_json)),
 recipe_json TEXT CHECK(recipe_json IS NULL OR json_valid(recipe_json)),
 status TEXT NOT NULL CHECK(status IN ('PROPOSED','INVALID','CONFIRMED','FAILED')),
 error_code TEXT, created_at TEXT NOT NULL, confirmed_at TEXT,
 task_id TEXT REFERENCES editing_task(id));
CREATE INDEX IF NOT EXISTS idx_edit_plan_source ON editing_plan(source_sha,created_at);
COMMIT;
