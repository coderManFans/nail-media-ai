-- V3 识别运行记录（append-only）。可重复执行；不改动任何既有表。
CREATE TABLE IF NOT EXISTS recognition_runs (
    run_id TEXT PRIMARY KEY,
    image_sha TEXT NOT NULL,
    model TEXT NOT NULL,
    strategy_version TEXT NOT NULL,
    skill_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    output TEXT,
    issues TEXT NOT NULL DEFAULT '[]',
    flags TEXT NOT NULL DEFAULT '[]',
    error TEXT,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS recognition_runs_by_image ON recognition_runs(image_sha, created DESC);
