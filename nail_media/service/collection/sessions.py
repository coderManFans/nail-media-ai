"""平台登录状态：采集前必须先"登录"，而不是勾一个授权确认框。

事实依据（2026-12-19 核实）：
- 小红书、抖音：必须登录后才有可用的搜索/详情接口，本项目通过 MediaCrawler 扫码登录
  （`LOGIN_TYPE = "qrcode"`），登录态保存在 `browser_data/<platform>_user_data_dir`；
- TikTok：关键词搜索同样需要登录态；本项目当前只做"给定链接清单"，
  因此在该模式下不要求登录（登录态缺失只影响搜索模式）；
- 百度图片：公开检索，不需要登录。

本模块只做**只读检测**：不发起登录、不读取、不打印任何 Cookie 内容。
判断"是否已登录"用的是平台**会话 cookie 是否存在**（只看加密值长度是否大于 0），
从不查询 `value` / `encrypted_value` 本身，也不把 cookie 名称列表写进日志或接口。
仅凭"profile 目录存在"会误判：浏览器启动过就会留下目录（抖音未扫码登录时实测如此）。
"""
from __future__ import annotations

import os
import time
from pathlib import Path

# 仓库根目录的兄弟目录即 MediaCrawler；用文件位置解析，避免依赖启动时的工作目录。
REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PROJECT = REPO_ROOT.parent / "MediaCrawler"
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
               "hint": "关键词搜索需要登录（用真实浏览器打开 TikTok 扫码）；链接清单不需要。"},
}
# 不需要登录的采集模式：本地导出导入、给定链接清单。
# `live` = 通过 MediaCrawler 实时抓取（关键词/指定内容），必须先登录。
# 各平台表示"已登录"的会话 cookie 名称（只判断存在与否）
SESSION_COOKIES = {"xiaohongshu": ("web_session",), "douyin": ("sessionid", "sessionid_ss"),
                   "tiktok": ("sessionid", "sessionid_ss")}
LOGIN_FREE_MODES = {"import", "link_list"}
# live = 实时抓取（指定内容）；search = 按关键词实时发现（同样需要登录）
LIVE_MODES = {"live", "search"}
MODES = ("live", "search", "import", "link_list")


def project_dir(project=None):
    """MediaCrawler 项目目录：显式参数 > 环境变量 > 默认相对路径。"""
    if project:
        path = Path(project).expanduser()
    else:
        path = Path(os.environ.get(PROJECT_ENV) or DEFAULT_PROJECT).expanduser()
    return path if path.is_absolute() else (REPO_ROOT / path).resolve()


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


def _cookies_db(platform, project=None):
    path = session_path(platform, project)
    return None if path is None else path / "Default" / "Cookies"


def session_present(platform, project=None):
    """登录态是否真实存在：只看平台会话 cookie 的加密值长度，不取值。

    返回 (present, checked)：checked 为 False 表示无法判定（文件缺失/被占用/无可读表）。
    """
    names = SESSION_COOKIES.get(platform)
    path = _cookies_db(platform, project)
    if not names or path is None or not path.exists():
        return False, True
    import sqlite3
    marks = ",".join("?" * len(names))
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
        try:
            rows = con.execute(
                f"SELECT name FROM cookies WHERE name IN ({marks}) "
                "AND COALESCE(length(encrypted_value), 0) + COALESCE(length(value), 0) > 0",
                names).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return False, False
    return bool(rows), True


def status(platform, project=None, *, mode=None):
    """单个平台的登录状态（只读）。"""
    spec = PLATFORMS.get(platform)
    if spec is None:
        return {"platform": platform, "label": platform, "known": False,
                "requires_login": False, "logged_in": False,
                "login_required_for_live": False,
                "hint": "未知平台，未做登录校验。"}
    path = session_path(platform, project)
    state = _dir_state(path) if path is not None else {"exists": False, "entries": 0,
                                                     "updated_at": None}
    # 真实登录态（有平台会话 cookie）与"当前模式是否必须登录"是两件事
    present, verified = session_present(platform, project)
    required = bool(spec["requires_login"]) and mode not in LOGIN_FREE_MODES
    return {"platform": platform, "label": spec["label"], "known": True,
            "requires_login": required, "logged_in": present or not required,
            "session_present": present, "session_verified": verified, "mode": mode,
            "login_required_for_live": bool(spec["requires_login"]),
            "checked_at": time.time(),
            "session_dir": str(path) if path is not None else None,
            "last_login": state["updated_at"],
            "hint": "已检测到登录会话。" if present
            else (spec["hint"] if not verified else
                  spec["hint"] if required
                  else "当前模式不需要登录；如需实时采集请先登录。")}


def task_mode(task):
    """判断采集任务属于哪种模式：实时(指定内容) / 关键词发现 / 本地导入 / 链接清单。"""
    if task.get("mode") in MODES:
        return task["mode"]
    if task.get("specified_ids"):
        return "live"
    source = str(task.get("input") or "")
    if source.endswith(".json"):
        return "link_list"
    if source:
        return "import"
    if task.get("keyword") and task.get("platform") in ("xiaohongshu", "douyin", "tiktok"):
        return "search"
    return "live"


SEARCH_URLS = {
    "douyin": "https://www.douyin.com/search/{keyword}",
    "xiaohongshu": "https://www.xiaohongshu.com/search_result?keyword={keyword}",
    "tiktok": "https://www.tiktok.com/search?q={keyword}",
}


def access_url(task):
    """本次采集"访问过"的地址：关键词任务记录平台搜索页，指定内容记录帖子链接。"""
    from urllib.parse import quote

    platform = str(task.get("platform") or "")
    mode = task_mode(task)
    if mode == "search" and platform in SEARCH_URLS:
        keyword = str(task.get("keyword") or "").strip()
        if not keyword:
            return None
        return SEARCH_URLS[platform].format(keyword=quote(keyword))
    if mode == "live" and platform in ("douyin", "xiaohongshu"):
        ids = [str(item).strip() for item in (task.get("specified_ids") or []) if str(item).strip()]
        if not ids:
            return None
        template = "https://www.douyin.com/video/{id}" if platform == "douyin" \
            else "https://www.xiaohongshu.com/explore/{id}"
        return "\n".join(template.format(id=item) for item in ids[:20])
    return None


def all_status(project=None, tasks=()):
    """全部平台状态；`tasks` 决定每个平台实际使用的采集模式。"""
    modes = {}
    for task in tasks:
        platform = task.get("platform")
        if platform:
            # 同一平台多个任务时，只要有一个需要登录的模式，就按需要登录提示
            mode = task_mode(task)
            if modes.get(platform) not in LIVE_MODES:
                modes[platform] = mode
    return [status(platform, project, mode=modes.get(platform)) for platform in PLATFORMS]


def require_login(platform, project=None, *, mode=None):
    """采集前置校验：未登录时抛出 PermissionError（供接口层转成 409）。"""
    state = status(platform, project, mode=mode)
    if state["requires_login"] and not state["logged_in"]:
        raise PermissionError(f"{state['label']}需要登录后才能采集：{state['hint']}")
    return state