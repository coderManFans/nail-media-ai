"""用户互动数据同步路由：匿名汇总从云端 interactions.json 落到本地库并展示。

数据流：小程序云函数 reportInteraction 聚合写云端 meta/interactions.json
        -> 工作台定时任务（每 2 分钟 + 服务重启时）拉取落 SQLite
        -> GET /api/interactions 供前端展示热度与用户反馈标签。

契约：INTERACT-BR-001..006。匿名汇总，不含用户身份；标签独立存 user_tags，
不写入作品 tags 权威源（不混入 AI 标签）。凭证只从环境变量读取，API 不回传密钥。
"""
import json
import os
import re
import sqlite3
import threading
import time
import urllib.request
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

INTERACTIONS_KEY = "meta/interactions.json"
INTERACTIONS_URL = (
    "https://6368-chilly-sloth-d3g866iwx1c812c87-1569944447.cos.ap-shanghai.myqcloud.com/"
    + INTERACTIONS_KEY
)
SYNC_INTERVAL_SECONDS = 120  # 每 2 分钟（真机点完尽快在工作台可见）
WORK_ID_RE = re.compile(r"^(cloud_[0-9a-fA-F]{8,64}|w_[A-Za-z0-9_\-]{1,60})$")
REACTION_KEYS = ("like", "dislike", "pretty", "ugly")


class SyncInput(BaseModel):
    dry_run: bool = True
    confirm_authorized: bool = False


# ---------- INTERACT-BR-001 纯函数：规范化 / 展示 ----------
def _nonneg(value) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return 0
    return n if n > 0 else 0


def normalize_work_id(raw) -> str | None:
    if not isinstance(raw, str) or not WORK_ID_RE.match(raw):
        return None
    return raw


def normalize_cloud_payload(payload) -> dict:
    """把云端原始数据规范化：过滤非法 workId、补齐字段、去除非正值。"""
    out = {}
    for raw_id, raw in (payload or {}).items():
        wid = normalize_work_id(raw_id)
        if not wid or not isinstance(raw, dict):
            continue
        reactions = raw.get("reactions") if isinstance(raw.get("reactions"), dict) else {}
        user_tags = raw.get("userTags") if isinstance(raw.get("userTags"), dict) else {}
        tags = {}
        for tag, count in user_tags.items():
            t = str(tag).strip()[:10]
            n = _nonneg(count)
            if t and n:
                tags[t] = tags.get(t, 0) + n
        out[wid] = {
            "reactions": {k: _nonneg(reactions.get(k)) for k in REACTION_KEYS},
            "favs": _nonneg(raw.get("favs")),
            "rateSum": _nonneg(raw.get("rateSum")),
            "rateCount": _nonneg(raw.get("rateCount")),
            "userTags": tags,
            "updatedAt": _nonneg(raw.get("updatedAt")),
        }
    return out


def view_record(rec: dict) -> dict:
    """展示视图：算平均分与热度（反应总数 + 收藏），保留用户标签独立区。"""
    rate_count = _nonneg(rec.get("rateCount"))
    rate_sum = _nonneg(rec.get("rateSum"))
    rate_avg = round(rate_sum / rate_count, 2) if rate_count else 0
    reactions = {k: _nonneg((rec.get("reactions") or {}).get(k)) for k in REACTION_KEYS}
    heat = sum(reactions.values()) + _nonneg(rec.get("favs"))
    return {
        "reactions": reactions,
        "favs": _nonneg(rec.get("favs")),
        "rateSum": rate_sum,
        "rateCount": rate_count,
        "rateAvg": rate_avg,
        "heat": heat,
        "userTags": dict(rec.get("userTags") or {}),
        "updatedAt": _nonneg(rec.get("updatedAt")),
    }


# ---------- INTERACT-BR-002 本地存储 ----------
class InteractionRepository:
    """SQLite 表 interactions：work_id 主键，payload 为规范化 JSON。整表替换保证与云端一致。"""

    def __init__(self, root: Path):
        self.path = Path(root) / "interactions.sqlite3"
        with sqlite3.connect(self.path) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS interactions ("
                "work_id TEXT PRIMARY KEY, payload TEXT NOT NULL)"
            )

    def replace_all(self, rows: dict) -> int:
        payload = [(wid, json.dumps(rec, ensure_ascii=False)) for wid, rec in rows.items()]
        with sqlite3.connect(self.path) as db:
            db.execute("DELETE FROM interactions")
            if payload:
                db.executemany("INSERT INTO interactions(work_id, payload) VALUES (?, ?)", payload)
        return len(payload)

    def all(self) -> dict:
        with sqlite3.connect(self.path) as db:
            rows = db.execute("SELECT work_id, payload FROM interactions").fetchall()
        out = {}
        for wid, payload in rows:
            try:
                out[wid] = json.loads(payload)
            except (ValueError, TypeError):
                continue
        return out


# ---------- INTERACT-BR-003 拉取与编排 ----------
def fetch_interactions(url: str = INTERACTIONS_URL) -> dict:
    """从公有读直链拉取云端互动聚合；404/空/网络异常视为空。

    COS 公有读直链经 CDN 缓存，云函数刚写入的新数据可能被旧缓存遮蔽，
    导致真机已上报但工作台同步为 0。因此加时间戳 query + no-cache 请求头绕过 CDN。
    """
    try:
        sep = "&" if "?" in url else "?"
        bust_url = url + sep + "_t=" + str(int(time.time() * 1000))
        req = urllib.request.Request(
            bust_url, headers={"Cache-Control": "no-cache", "Pragma": "no-cache"}
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def run_sync(root: Path, *, payload=None) -> dict:
    """拉取云端数据 -> 规范化 -> 整表替换本地库。返回本次同步统计。"""
    raw = payload if payload is not None else fetch_interactions()
    clean = normalize_cloud_payload(raw)
    synced = InteractionRepository(root).replace_all(clean)
    return {
        "ok": True,
        "synced": synced,
        "skipped": max(0, len(raw or {}) - synced),
        "totalWorks": len(clean),
    }


# ---------- INTERACT-BR-006 定时任务 ----------
class InteractionScheduler:
    """守护线程定时器：启动时立即同步一次，此后每 2 分钟一次。锁防重入。"""

    def __init__(self, root: Path, interval: int = SYNC_INTERVAL_SECONDS):
        self.root = Path(root)
        self.interval = interval
        self._lock = threading.Lock()
        self._running = False
        self._thread = None
        self.sync_fn = lambda: run_sync(self.root)

    def _run_once(self):
        if not self._lock.acquire(blocking=False):
            return None
        try:
            return self.sync_fn()
        finally:
            self._lock.release()

    def start(self):
        if self._running:
            return
        self._running = True
        # 首次同步在线程里立即执行（服务重启补同步），随后同一线程进入周期循环
        self._thread = threading.Thread(target=self._loop, daemon=True, name="interaction-sync")
        self._thread.start()

    def _loop(self):
        self._run_once()  # 启动即同步
        while not _stop_event.is_set():
            if _stop_event.wait(self.interval):
                break
            self._run_once()


_stop_event = threading.Event()


def register(app: FastAPI, ctx) -> None:
    scheduler = InteractionScheduler(ctx.root)

    @app.get("/api/interactions")
    def get_interactions(workId: str | None = None):
        rows = InteractionRepository(ctx.root).all()
        if workId:
            rows = {k: v for k, v in rows.items() if k == workId}
        views = {wid: view_record(rec) for wid, rec in rows.items()}
        return {"total": len(views), "works": views}

    @app.post("/api/interactions/sync")
    def manual_sync(body: SyncInput, request: Request):
        ctx.block_in_demo('云端互动数据同步')
        if body.dry_run:
            raw = fetch_interactions()
            clean = normalize_cloud_payload(raw)
            return {
                "dry_run": True,
                "would_sync": len(clean),
                "skipped": max(0, len(raw) - len(clean)),
                "written": False,
            }
        ctx.check_write(request)
        if not body.confirm_authorized:
            raise HTTPException(403, "真实同步需显式确认已授权")
        try:
            return run_sync(ctx.root)
        except (OSError, sqlite3.Error) as exc:
            raise HTTPException(500, "同步失败: " + str(exc))

    @app.on_event("startup")
    def _on_startup():
        # 定时同步：服务重启立即同步一次，此后每 2 分钟；守护线程随进程退出。
        # 测试/禁用环境可设 NAIL_MEDIA_DISABLE_SCHEDULER=1 关闭。
        if os.environ.get("NAIL_MEDIA_DISABLE_SCHEDULER") == "1":
            return
        scheduler.start()

    app.state.interaction_scheduler = scheduler
