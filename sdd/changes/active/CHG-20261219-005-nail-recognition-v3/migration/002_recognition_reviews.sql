-- 人工复核结果（append-only）。可重复执行；与 repository/recognition_runs.SCHEMA 保持一致。
CREATE TABLE IF NOT EXISTS recognition_reviews (
    review_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    nail_shape TEXT,
    nail_length TEXT,
    note TEXT,
    reviewer TEXT,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS recognition_reviews_by_run ON recognition_reviews(run_id, created DESC);
