"""采集节奏闸门：同一平台两次真实采集之间强制留出冷却时间。

手动执行最容易踩风控的点不是单次抓多少，而是"失败/不满意就再点一次"。这里按平台
记录上一次真正发过请求的时间，冷却期内拒绝启动并给出剩余分钟数，避免把账号打进去。

记录写在 `runtime/media-library/collection-logs/last-run-<platform>.json`，
默认冷却 15 分钟，可用环境变量 `NAIL_MEDIA_COLLECTION_COOLDOWN_MINUTES` 调整。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

DEFAULT_COOLDOWN_MINUTES = 15.0
STATE_DIR = Path("collection-logs")


def cooldown_seconds() -> float:
    try:
        minutes = float(os.environ.get("NAIL_MEDIA_COLLECTION_COOLDOWN_MINUTES",
                                       DEFAULT_COOLDOWN_MINUTES))
    except (TypeError, ValueError):
        minutes = DEFAULT_COOLDOWN_MINUTES
    return max(0.0, minutes) * 60


def state_path(root, platform: str) -> Path:
    return Path(root) / STATE_DIR / f"last-run-{platform}.json"


def last_run(root, platform: str) -> dict:
    path = state_path(root, platform)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def wait_remaining(root, platform: str, *, now: float | None = None) -> float:
    """距离下次允许采集还剩多少秒；0 表示可以采集。"""
    window = cooldown_seconds()
    if window <= 0:
        return 0.0
    stamp = last_run(root, platform).get("timestamp")
    if not isinstance(stamp, (int, float)):
        return 0.0
    elapsed = (now if now is not None else time.time()) - stamp
    return max(0.0, window - elapsed)


def note(root, platform: str, *, task_id: str | None = None, now: float | None = None) -> None:
    """记下本次真实采集的起点（在发出请求之前调用，失败也算占用冷却）。"""
    path = state_path(root, platform)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"platform": platform, "task_id": task_id,
               "timestamp": now if now is not None else time.time()}
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)


def guard(root, platform: str, task: dict | None = None) -> dict | None:
    """返回 blocked 结果（含中文提示）或 None。

    只有真正会访问平台的任务参与限流：本地导入（import / link_list）不受影响；
    任务里显式写了 cooldown_minutes=0 可以豁免（排查问题用）。
    """
    if task is not None:
        if task.get("mode") in ("import", "link_list"):
            return None
        if task.get("cooldown_minutes") == 0:
            return None
    remaining = wait_remaining(root, platform)
    if remaining <= 0:
        return None
    minutes = max(1, int(remaining // 60 + (1 if remaining % 60 else 0)))
    return {"status": "blocked", "errors": ["cooldown"], "cooldown_seconds": int(remaining),
            "detail": f"距上次采集不足 {minutes} 分钟，为避免风控本次不执行；"
                      f"约 {minutes} 分钟后再点“立即执行”。"}