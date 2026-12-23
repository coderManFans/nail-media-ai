-- SQLite additive migration; execute only after backup and crawler_assets existence check.
PRAGMA foreign_keys=ON;
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS editing_recipe (
 id TEXT PRIMARY KEY, -- immutable recipe revision ID
 name TEXT NOT NULL, version INTEGER NOT NULL CHECK(version>0),
 recipe_json TEXT NOT NULL CHECK(json_valid(recipe_json)), -- canonical recipe
 created_at TEXT NOT NULL, UNIQUE(name,version));
CREATE TABLE IF NOT EXISTS editing_task (
 id TEXT PRIMARY KEY, recipe_id TEXT NOT NULL REFERENCES editing_recipe(id),
 status TEXT NOT NULL CHECK(status IN ('QUEUED','RUNNING','SUCCEEDED','PARTIAL','FAILED','CANCELLED')),
 request_key TEXT NOT NULL UNIQUE, -- client idempotency key
 cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK(cancel_requested IN (0,1)),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS editing_run (
 id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES editing_task(id),
 source_sha TEXT NOT NULL REFERENCES crawler_assets(sha256), -- original identity
 parent_id TEXT REFERENCES asset_derivative(id), -- optional input derivative
 input_sha TEXT NOT NULL, recipe_snapshot TEXT NOT NULL CHECK(json_valid(recipe_snapshot)),
 tool_snapshot TEXT NOT NULL CHECK(json_valid(tool_snapshot)),
 status TEXT NOT NULL CHECK(status IN ('QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED')),
 execution_key TEXT NOT NULL UNIQUE, fence INTEGER NOT NULL DEFAULT 0,
 lease_until TEXT, worker_id TEXT, error_code TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS editing_run_step (
 run_id TEXT NOT NULL REFERENCES editing_run(id), step_no INTEGER NOT NULL CHECK(step_no>=0),
 tool_id TEXT NOT NULL, params_json TEXT NOT NULL CHECK(json_valid(params_json)),
 status TEXT NOT NULL CHECK(status IN ('PENDING','RUNNING','SUCCEEDED','SKIPPED','FAILED','CANCELLED')),
 attempts INTEGER NOT NULL DEFAULT 0, input_sha TEXT, output_sha TEXT, output_path TEXT,
 metrics_json TEXT, error_code TEXT, started_at TEXT, finished_at TEXT, PRIMARY KEY(run_id,step_no));
CREATE TABLE IF NOT EXISTS asset_derivative (
 id TEXT PRIMARY KEY, source_sha TEXT NOT NULL REFERENCES crawler_assets(sha256),
 parent_id TEXT REFERENCES asset_derivative(id), run_id TEXT NOT NULL UNIQUE REFERENCES editing_run(id),
 output_sha TEXT NOT NULL, version INTEGER NOT NULL CHECK(version>0), derivative_type TEXT NOT NULL,
 local_path TEXT NOT NULL, width INTEGER NOT NULL CHECK(width>0), height INTEGER NOT NULL CHECK(height>0),
 file_size INTEGER NOT NULL CHECK(file_size>0), quality_report TEXT NOT NULL CHECK(json_valid(quality_report)),
 review_status TEXT NOT NULL DEFAULT 'PENDING' CHECK(review_status IN ('PENDING','APPROVED','REJECTED')),
 review_reason TEXT, reviewed_at TEXT, reviewed_by TEXT, created_at TEXT NOT NULL,
 UNIQUE(source_sha,version));
CREATE TABLE IF NOT EXISTS editing_publication (
 id TEXT PRIMARY KEY, derivative_id TEXT NOT NULL REFERENCES asset_derivative(id),
 work_id TEXT NOT NULL, slot INTEGER NOT NULL CHECK(slot>=0), -- stable work and image position
 status TEXT NOT NULL CHECK(status IN ('PREPARED','UPLOADED','PUBLISHED','FAILED','RECONCILIATION_REQUIRED','ROLLED_BACK')),
 old_url TEXT NOT NULL, new_url TEXT NOT NULL, object_key TEXT NOT NULL,
 expected_manifest_sha TEXT NOT NULL, backup_path TEXT NOT NULL, error_code TEXT,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_edit_run_queue ON editing_run(status,created_at);
CREATE INDEX IF NOT EXISTS idx_edit_run_source ON editing_run(source_sha);
CREATE INDEX IF NOT EXISTS idx_edit_derivative_review ON asset_derivative(review_status,created_at);
CREATE INDEX IF NOT EXISTS idx_edit_publication_work ON editing_publication(work_id,slot,created_at);
COMMIT;
