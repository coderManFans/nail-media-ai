"""平台登录状态：采集前必须先"登录"，而不是勾一个授权确认框。

事实依据（2026-12-19 核实）：
- 小红书、抖音：必须登录后才有可用的搜索/详情接口，本项目通过 MediaCrawler 扫码登录
  （`LOGIN_TYPE = "qrcode"`），登录态保存在 `browser_data/<platform>_user_data_dir`；
- TikTok：关键词搜索同样需要登录态；本项目当前只做"给定链接清单"，
  因此在该模式下不要求登录（登录态缺失只影响搜索模式）；
- 百度图片：公开检索，不需要登录。

本模块只做**只读检测**：不发起登录、不读取、不打印任何 Cookie 内容，
只判断会话目录是否存在及最后更新时间，用于前端提示与采集前拦截。
"""
from __future__ import annotations

import os
import time
from pathlib import Path

DEFAULT_PROJECT = Path("../../MediaCrawler")
PROJECT_ENV = "NAIL_MEDIA_CRAWLER_PROJECT"
SESSION_DIR_NAME = "%s_user_data_dir"

PLATFORMS = {
    "baidu": {"label": "百度图片", "requires_login": False, "session": None,
              "hint": "公开图片检索，无需登录。"},
    "xiaohongshu": {"label": "小红书", "requires_login": True, "session": "xhs",
                    "hint": "需要登录：在 MediaCrawler 里扫码登录后再采集。"},
    "douyin": {"label": "抖音", "requires_login": True, "session": "dy",
               "hint": "需要登录：在 MediaCrawler 里扫码登录后再采集。"},
    "tiktok": {"label": "TikTok", "requires_login": True, "session": "tiktok",
               "hint": "关键词搜索需要登录；当前支持的“链接清单”模式不需要。"},
}
# 不需要登录的采集模式：本地导出导入、给定链接清单。
# `live` = 通过 MediaCrawler 实时抓取（关键词/指定内容），必须先登录。
LOGIN_FREE_MODES = {"import", "link_list"}
MODES = ("live", "import", "link_list")


def project_dir(project=None):
    """MediaCrawler 项目目录：显式参数 > 环境变量 > 默认相对路径。"""
    if project:
        return Path(project).expanduser()
    return Path(os.environ.get(PROJECT_ENV) or DEFAULT_PROJECT).expanduser()


def session_path(platform, project=None):
    """会话目录；不需要登录的平台返回 None。"""
    spec = PLATFORMS.get(platform)
    if not spec or not spec["session"]:
        return None
    return project_dir(project) / "browser_data" / (SESSION_DIR_NAME % spec["session"])


def _dir_state(path):
    """目录是否存在、有多少条目、最后更新时间（不含文件内容）。"""
    try:
        entries = list(path.iterdir())
    except (OSError, AttributeError):
        return {"exists": False, "entries": 0, "updated_at": None}
    updated = None
    for entry in entries:
        try:
            stamp = entry.stat().st_mtime
        except OSError:
            continue
        updated = stamp if updated is None else max(updated, stamp)
    return {"exists": True, "entries": len(entries), "updated_at": updated}


def status(platform, project=None, *, mode=None):
    """单个平台的登录状态（只读）。"""
    spec = PLATFORMS.get(platform)
    if spec is None:
        return {"platform": platform, "label": platform, "known": False,
                "requires_login": False, "logged_in": False,
                "login_required_for_live": False,
                "hint": "未知平台，未做登录校验。"}
    if not spec["requires_login"] or (mode in LOGIN_FREE_MODES):
        hint = spec["hint"] if spec["requires_login"] and mode in LOGIN_FREE_MODES \
            else spec["hint"]
        return {"platform": platform, "label": spec["label"], "known": True,
                "requires_login": False, "logged_in": True, "mode": mode,
                "login_required_for_live": spec["requires_login"],
                "checked_at": time.time(), "hint": hint}
    path = session_path(platform, project)
    state = _dir_state(path)
    logged_in = state["exists"] and state["entries"] > 0
    return {"platform": platform, "label": spec["label"], "known": True,
            "requires_login": True, "logged_in": logged_in, "mode": mode,
            "login_required_for_live": True,
            "checked_at": time.time(),
            "session_dir": str(path),
            "last_login": state["updated_at"],
            "hint": spec["hint"] if not logged_in
            else "已检测到登录会话；如提示失效请在 MediaCrawler 重新扫码登录。"}


def task_mode(task):
    """判断采集任务属于哪种模式：实时抓取 / 本地导入 / 链接清单。"""
    if task.get("mode") in MODES:
        return task["mode"]
    if task.get("specified_ids") or task.get("project"):
        return "live"
    source = str(task.get("input") or "")
    if source.endswith(".json"):
        return "link_list"
    if source:
        return "import"
    return "live"


def all_status(project=None, tasks=()):
    """全部平台状态；`tasks` 决定每个平台实际使用的采集模式。"""
    modes = {}
    for task in tasks:
        platform = task.get("platform")
        if platform:
            # 同一平台多个任务时，只要有一个需要登录的模式，就按需要登录提示
            mode = task_mode(task)
            if modes.get(platform) != "live":
                modes[platform] = mode
    return [status(platform, project, mode=modes.get(platform)) for platform in PLATFORMS]


def require_login(platform, project=None, *, mode=None):
    """采集前置校验：未登录时抛出 PermissionError（供接口层转成 409）。"""
    state = status(platform, project, mode=mode)
    if state["requires_login"] and not state["logged_in"]:
        raise PermissionError(f"{state['label']}需要登录后才能采集：{state['hint']}")
    return state