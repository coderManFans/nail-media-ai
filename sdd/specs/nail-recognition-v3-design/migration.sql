-- Candidate migration: review integration and backup before applying.
CREATE TABLE IF NOT EXISTS recognition_runs (
 run_id TEXT PRIMARY KEY, image_sha TEXT NOT NULL, model TEXT NOT NULL,
 strategy_version TEXT NOT NULL, skill_hash TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('success','review','failed')),
 raw_payload TEXT, normalized_payload TEXT, review_reasons TEXT,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_recognition_runs_image ON recognition_runs(image_sha,strategy_version);
