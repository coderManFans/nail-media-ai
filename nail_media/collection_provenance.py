"""Collection observations, committed with the catalog asset transaction."""
import time

def ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS collection_asset_events (
        run_id TEXT NOT NULL, task_id TEXT NOT NULL, platform TEXT NOT NULL,
        keyword TEXT NOT NULL, observed_sha TEXT NOT NULL, asset_sha TEXT NOT NULL,
        match_type TEXT NOT NULL, collected_at REAL NOT NULL, source_domain TEXT,
        PRIMARY KEY(run_id, observed_sha)
    )""")
    if "kind" not in {r[1] for r in db.execute("PRAGMA table_info(collection_asset_events)")}:
        db.execute("ALTER TABLE collection_asset_events ADD COLUMN kind TEXT NOT NULL DEFAULT 'image'")
    db.execute("CREATE INDEX IF NOT EXISTS collection_events_task ON collection_asset_events(task_id,collected_at)")
    db.execute("CREATE INDEX IF NOT EXISTS collection_events_asset ON collection_asset_events(asset_sha,collected_at)")

def record(db, task, observed_sha, asset_sha, match_type, source_domain=None, kind='image'):
    if not task.get("_run_id"):
        return
    ensure(db)
    db.execute("INSERT OR IGNORE INTO collection_asset_events VALUES (?,?,?,?,?,?,?,?,?,?)",
        (task["_run_id"],task["id"],task["platform"],task.get("keyword",""),observed_sha,asset_sha,match_type,time.time(),source_domain,kind))

def query(db, *, task_id=None, run_id=None, asset_sha=None, start=None, end=None, limit=20, offset=0):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='collection_asset_events'").fetchone():
        return {"total":0,"items":[]}
    columns={r[1] for r in db.execute("PRAGMA table_info(collection_asset_events)")}
    projection="*" if "kind" in columns else "*, 'image' AS kind"
    clauses, args = [], []
    for column, operator, value in (("task_id","=",task_id),("run_id","=",run_id),("asset_sha","=",asset_sha),("collected_at",">=",start),("collected_at","<",end)):
        if value is not None:
            clauses.append(column+operator+"?")
            args.append(value)
    where = " WHERE "+" AND ".join(clauses) if clauses else ""
    total = db.execute("SELECT COUNT(*) FROM collection_asset_events"+where,args).fetchone()[0]
    cursor = db.execute("SELECT "+projection+" FROM collection_asset_events"+where+" ORDER BY collected_at DESC,run_id,observed_sha LIMIT ? OFFSET ?",(*args,limit,offset))
    names = [d[0] for d in cursor.description]
    return {"total":total,"items":[dict(zip(names,row)) for row in cursor]}
