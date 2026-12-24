-- ===== catalog.sqlite3 =====
CREATE TABLE media (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE imported_posts (platform_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE imported_post_assets (platform_id TEXT, sha256 TEXT, kind TEXT, PRIMARY KEY(platform_id,sha256,kind));
CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT);
CREATE TABLE crawler_observations (platform TEXT, keyword TEXT, observed_sha TEXT, asset_sha TEXT, match_type TEXT, PRIMARY KEY(platform,keyword,observed_sha));
CREATE TABLE video_assets (
            sha256 TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE video_sources (
            media_id TEXT PRIMARY KEY, platform TEXT NOT NULL,
            source_url TEXT NOT NULL, asset_sha TEXT NOT NULL,
            payload TEXT NOT NULL);
CREATE TABLE video_frames (video_sha TEXT, frame_index INTEGER, interval REAL, image_sha TEXT, payload TEXT, PRIMARY KEY(video_sha,frame_index,interval));
CREATE TABLE frame_runs (video_sha TEXT, interval REAL, maximum INTEGER, PRIMARY KEY(video_sha,interval,maximum));
CREATE TABLE image_tags (
            image_sha TEXT, model TEXT, version TEXT, status TEXT, payload TEXT,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(image_sha,model,version));
CREATE TABLE image_features (image_sha TEXT, version TEXT, payload TEXT, PRIMARY KEY(image_sha,version));
CREATE TABLE image_clusters (cluster_id TEXT PRIMARY KEY, representative_sha TEXT, version TEXT);
CREATE TABLE image_cluster_members (image_sha TEXT PRIMARY KEY, cluster_id TEXT, payload TEXT);
CREATE TABLE tag_review_queue (
            image_sha TEXT, primary_model TEXT, backup_model TEXT, state TEXT,
            payload TEXT, PRIMARY KEY(image_sha,primary_model,backup_model));
CREATE TABLE image_recommendations (image_sha TEXT,model TEXT,tag_version TEXT,rule_version TEXT,payload TEXT,PRIMARY KEY(image_sha,model,tag_version,rule_version));
CREATE TABLE image_vectors (image_sha TEXT, encoder TEXT, dimension INTEGER, vector BLOB, PRIMARY KEY(image_sha,encoder));
CREATE TABLE manual_tags (image_sha TEXT PRIMARY KEY,payload TEXT NOT NULL,updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE tag_dictionary (category TEXT, code TEXT, label TEXT NOT NULL, enabled INTEGER NOT NULL, builtin INTEGER NOT NULL, PRIMARY KEY(category,code), UNIQUE(category,label));
CREATE TABLE collection_asset_events (
        run_id TEXT NOT NULL, task_id TEXT NOT NULL, platform TEXT NOT NULL,
        keyword TEXT NOT NULL, observed_sha TEXT NOT NULL, asset_sha TEXT NOT NULL,
        match_type TEXT NOT NULL, collected_at REAL NOT NULL, source_domain TEXT, kind TEXT NOT NULL DEFAULT 'image',
        PRIMARY KEY(run_id, observed_sha)
    );
CREATE INDEX collection_events_task ON collection_asset_events(task_id,collected_at);
CREATE INDEX collection_events_asset ON collection_asset_events(asset_sha,collected_at);
CREATE TABLE nail_part_candidates(
                image_sha TEXT, source_model TEXT, review_model TEXT, source_payload TEXT,
                state TEXT, payload TEXT, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(image_sha,source_model,review_model));
CREATE TABLE nail_part_history (id INTEGER PRIMARY KEY, image_sha TEXT, source_model TEXT, review_model TEXT, source_payload TEXT, state TEXT, payload TEXT, updated_at TEXT);

-- ===== production.sqlite3 =====
CREATE TABLE runs (id INTEGER PRIMARY KEY, identity TEXT, state TEXT);
CREATE TABLE steps (run_id INTEGER, name TEXT, state TEXT, payload TEXT, seconds REAL, PRIMARY KEY(run_id,name));

-- ===== collection-tasks.sqlite3 =====
CREATE TABLE task_state (
                id TEXT PRIMARY KEY, status TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                next_at REAL NOT NULL DEFAULT 0,
                updated_at REAL NOT NULL DEFAULT 0);
CREATE TABLE scheduler_control (id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL);

-- ===== task-runs.sqlite3 =====
CREATE TABLE task_runs (
                    id TEXT PRIMARY KEY, task_id TEXT NOT NULL, state TEXT NOT NULL,
                    started REAL NOT NULL, ended REAL, payload TEXT NOT NULL DEFAULT '{}'
                );
CREATE TABLE task_run_attempts (
                    run_id TEXT NOT NULL REFERENCES task_runs(id), attempt INTEGER NOT NULL,
                    started REAL NOT NULL, ended REAL NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY(run_id,attempt)
                );
CREATE INDEX task_runs_task ON task_runs(task_id,started);
CREATE TABLE task_run_config (
                    run_id TEXT PRIMARY KEY REFERENCES task_runs(id), snapshot TEXT NOT NULL
                );
CREATE TABLE processing_runs (
                    id TEXT PRIMARY KEY, config TEXT NOT NULL, created REAL NOT NULL
                );
CREATE TABLE task_run_stages (
                    run_id TEXT NOT NULL REFERENCES processing_runs(id),
                    stage TEXT NOT NULL, position INTEGER NOT NULL,
                    status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                    payload TEXT NOT NULL DEFAULT '{}',
                    PRIMARY KEY(run_id,stage)
                );

