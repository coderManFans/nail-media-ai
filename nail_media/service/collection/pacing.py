"""采集节奏闸门：同一平台两次真实采集之间强制留出冷却时间。

手动执行最容易踩风控的点不是单次抓多少，而是"失败/不满意就再点一次"。这里按平台
记录上一次真正发过请求的时间，冷却期内拒绝启动并给出剩余分钟数，避免把账号打进去。

记录写在 `runtime/media-library/collection-logs/last-run-<platform>.json`，
默认冷却 15 分钟，可用环境变量 `NAIL_MEDIA_COLLECTION_COOLDOWN_MINUTES` 调整。

连续"没抓到东西"（空结果、登录失效、风控拦截）会翻倍延长冷却：15 → 30 → 60 → 120 分钟封顶。
理由：多数空结果是平台已经在限流，立刻再试只会把账号推得更深；成功一次就把计数清零。

另外还有一道每日上限（默认每平台每天 6 次，`NAIL_MEDIA_COLLECTION_DAILY_CAP` 可调）：
手动执行很容易在一天里来回点，累计频率才是账号被标记的主因。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

DEFAULT_COOLDOWN_MINUTES = 15.0
MAX_COOLDOWN_MINUTES = 240.0
DEFAULT_DAILY_CAP = 6
RUNS_WINDOW_SECONDS = 24 * 3600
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


def runs_path(root, platform: str) -> Path:
    return Path(root) / STATE_DIR / f"runs-{platform}.json"


def daily_cap() -> int:
    try:
        value = int(os.environ.get("NAIL_MEDIA_COLLECTION_DAILY_CAP", DEFAULT_DAILY_CAP))
    except (TypeError, ValueError):
        value = DEFAULT_DAILY_CAP
    return max(0, value)


def recent_runs(root, platform: str, *, now: float | None = None) -> list[float]:
    try:
        stamps = json.loads(runs_path(root, platform).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(stamps, list):
        return []
    edge = (now if now is not None else time.time()) - RUNS_WINDOW_SECONDS
    return [float(s) for s in stamps if isinstance(s, (int, float)) and s > edge]


def last_run(root, platform: str) -> dict:
    path = state_path(root, platform)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def strikes(root, platform: str) -> int:
    value = last_run(root, platform).get("strikes")
    return value if isinstance(value, int) and value > 0 else 0


def effective_window(root, platform: str) -> float:
    """冷却窗口 = 基础间隔 × 2^连续失败次数（封顶 240 分钟）。"""
    base = cooldown_seconds()
    if base <= 0:
        return 0.0
    window = base * (2 ** min(strikes(root, platform), 4))
    return min(window, MAX_COOLDOWN_MINUTES * 60)


def wait_remaining(root, platform: str, *, now: float | None = None) -> float:
    """距离下次允许采集还剩多少秒；0 表示可以采集。"""
    window = effective_window(root, platform)
    if window <= 0:
        return 0.0
    stamp = last_run(root, platform).get("timestamp")
    if not isinstance(stamp, (int, float)):
        return 0.0
    elapsed = (now if now is not None else time.time()) - stamp
    return max(0.0, window - elapsed)


def _write(root, platform: str, payload: dict) -> None:
    path = state_path(root, platform)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)


def note(root, platform: str, *, task_id: str | None = None, now: float | None = None) -> None:
    """记下本次真实采集的起点（在发出请求之前调用，失败也算占用冷却）。"""
    stamp = now if now is not None else time.time()
    _write(root, platform, {"platform": platform, "task_id": task_id,
                            "timestamp": stamp, "strikes": strikes(root, platform)})
    stamps = recent_runs(root, platform, now=stamp) + [stamp]
    path = runs_path(root, platform)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(stamps), encoding="utf-8")
    temp.replace(path)


def record_outcome(root, platform: str, status: str | None) -> int:
    """成功清零，空结果/失败 +1；返回累计次数。"""
    # 就算没有 note 过（例如执行器在发请求前就失败了）也要记一笔：
    # 这次确实尝试过，冷却应该从现在开始算。
    state = last_run(root, platform) or {"platform": platform, "timestamp": time.time()}
    current = strikes(root, platform)
    if status in ("success", "success_with_warnings"):
        updated = 0
    elif status in ("empty_or_filtered", "blocked", "failed", "unconfigured"):
        updated = min(current + 1, 4)
    else:
        updated = current
    state["strikes"] = updated
    state["outcome"] = status
    _write(root, platform, state)
    return updated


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
    cap = daily_cap()
    used = len(recent_runs(root, platform))
    if cap and used >= cap:
        return {"status": "blocked", "errors": ["daily_cap"], "runs_today": used,
                "detail": f"今天已在{platform}采集 {used} 次，达到每日上限 {cap} 次；"
                          f"明天再试，避免账号被平台标记。"}
    remaining = wait_remaining(root, platform)
    if remaining <= 0:
        return None
    minutes = max(1, int(remaining // 60 + (1 if remaining % 60 else 0)))
    reason = "距上次采集不足" if not strikes(root, platform) else \
        f"连续 {strikes(root, platform)} 次没抓到内容，冷却已自动延长，"
    return {"status": "blocked", "errors": ["cooldown"], "cooldown_seconds": int(remaining),
            "detail": f"{reason} {minutes} 分钟内不执行；约 {minutes} 分钟后再点“立即执行”。"
                      f"这是为了避免平台风控，不是任务配置问题。"}