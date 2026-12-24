"""TikTok 关键词搜索：用已登录的真实浏览器抓搜索页，不逆向签名。

为什么不用官方 web 接口
-----------------------
TikTok 的 web 搜索接口 `/api/search/item/full/` 需要 `msToken` + `_signature`。
开源实现（Evil0ctal/Douyin_TikTok_Download_API，`src/dtk/platforms/tiktok/params.py`）
明确把签名排除在参数层之外，交给独立的签名层：
「`msToken` and `_signature` are not built here ... The signing layer owns them now.」
签名一变，整条链路就废。

为什么不用 yt-dlp 的列表提取
----------------------------
本机实测（yt-dlp 2026.11.23）：
- 单条视频 `yt-dlp --simulate https://www.tiktok.com/@_/video/<id>` → rc 0，可取到时长；
- 列表/标签页 `.../tag/nailart` → `No working app info is available`，
  且 yt-dlp 自己提示 `The program functionality for this site has been marked as broken`。

所以这里只做一件事：开真实 Chrome profile 打开搜索页，让浏览器自己完成签名与指纹，
把渲染出来的视频链接取回来。风控上等价于人在浏览，代价是慢。
节奏（随机起手、随机滚动间隔、限量滚动）与全局冷却/日上限配合使用。

本模块不做登录：登录在 `tiktok_login`，两者共用同一个浏览器 profile 目录。
"""
from __future__ import annotations

import random
import re
import time
from pathlib import Path
from urllib.parse import quote

SEARCH_URL = "https://www.tiktok.com/search?q={keyword}"
LOGIN_URL = "https://www.tiktok.com/login"

#: 搜索页里视频链接的路径；`@_` 不是真实账号，yt-dlp 只按视频 ID 解析。
VIDEO_PATH_RE = re.compile(r"/@[^/\"'\\]+/video/(\d{10,25})")

#: 未登录时搜索页给出的原话（英文站点 + 中文站点两种写法）。
LOGIN_WALL_MARKERS = ("log in to search for popular content", "登录以搜索")

#: 平台风控/人机验证的特征；命中任意一条就停止，不重试。
RISK_MARKERS = ("verify to continue", "unusual traffic", "too many requests",
                "please verify", "captcha", "请完成验证", "安全验证", "访问过于频繁")

MAX_LIMIT = 20

#: 页面几乎是空壳时的正文长度上限：TikTok 在未登录/被风控时会返回只含导航标签的页面。
#: 这种情况不能当成"没有新增素材"，否则会把风控伪装成正常空结果。
SHELL_PAGE_CHARS = 400


def profile_dir(project=None) -> Path | None:
    """浏览器 profile 目录（与登录态检测共用同一个路径）。"""
    from nail_media.service.collection import sessions
    return sessions.session_path("tiktok", project)


def available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return False
    return True


def search_url(keyword: str) -> str:
    return SEARCH_URL.format(keyword=quote(keyword.strip()))


def extract_video_ids(html: str) -> list[str]:
    """按出现顺序去重提取视频 ID。"""
    seen: dict[str, None] = {}
    for match in VIDEO_PATH_RE.finditer(html or ""):
        seen.setdefault(match.group(1), None)
    return list(seen)


def rows(keyword: str, video_ids) -> list[dict]:
    """转成 `tiktok_discovery` 的条目形状，可直接交给 `run_batch`。"""
    return [{"platform": "tiktok", "platform_id": pid, "keyword": keyword.strip(),
             "url": f"https://www.tiktok.com/@_/video/{pid}"} for pid in video_ids]


def _text_of(page) -> str:
    try:
        return str(page.inner_text("body") or "")[:4000].lower()
    except Exception:
        return ""


def _hit(text: str, markers) -> str | None:
    for marker in markers:
        if marker in text:
            return marker
    return None


def _default_launcher(profile, headless):
    """开一个持久化浏览器上下文（沿用真实 profile，登录态与指纹都在里面）。"""
    from playwright.sync_api import sync_playwright
    playwright = sync_playwright().start()
    kwargs = {"headless": headless, "locale": "en-US",
              "args": ["--disable-blink-features=AutomationControlled"]}
    try:
        context = playwright.chromium.launch_persistent_context(str(profile), **kwargs)
    except Exception as exc:
        _stop(playwright)
        if "existing browser session" in str(exc) or "正在现有的浏览器会话" in str(exc):
            raise RuntimeError("采集浏览器正在被另一个进程使用（例如登录窗口还没关闭），请先关闭后再执行") from exc
        raise
    # 会话可能来自"从日常 Chrome 导入"：每次启动都补一次，profile 自己丢了也不影响
    from nail_media.tool.tiktok import tiktok_session_import
    jar = tiktok_session_import.load_jar()
    if jar:
        try:
            context.add_cookies(jar)
        except Exception:
            pass
    page = context.new_page()
    return playwright, context, page


def _stop(playwright):
    try:
        playwright.stop()
    except Exception:
        pass


def _close(launcher_result):
    playwright, context, page = launcher_result
    for closeable in (context, playwright):
        try:
            closeable.close() if hasattr(closeable, "close") else closeable.stop()
        except Exception:
            pass


def search(keyword: str, limit: int = 10, *, profile=None, headless: bool = False,
           launcher=None, sleep=time.sleep, rng: random.Random | None = None,
           max_scrolls: int = 10, budget_seconds: float = 150.0) -> dict:
    """打开 TikTok 搜索页并按人类节奏滚动，取回不超过 `limit` 条视频 ID。

    返回 `{"status", "links", "found", "scrolled", "seconds", "detail"}`，
    status 取值：`ok` / `empty` / `login_required` / `risk_control`。
    """
    keyword = (keyword or "").strip()
    if not keyword:
        raise ValueError("TikTok 关键词搜索需要关键词")
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError("TikTok 单次采集数量必须在 1 到 20 之间")
    target = profile or profile_dir()
    if target is None:
        raise ValueError("未配置 TikTok 浏览器 profile 目录")
    rng = rng or random.Random()
    launcher = launcher or _default_launcher
    started = time.time()
    opened = launcher(target, headless)
    try:
        page = opened[-1]
        page.goto(search_url(keyword), wait_until="domcontentloaded", timeout=45000)
        sleep(rng.uniform(1.5, 3.0))        # 等首屏渲染，不抢
        text = _text_of(page)
        if _hit(text, RISK_MARKERS):
            return _result("risk_control", [], 0, started, _hit(text, RISK_MARKERS))
        if _hit(text, LOGIN_WALL_MARKERS):
            return _result("login_required", [], 0, started, _hit(text, LOGIN_WALL_MARKERS))
        found: list[str] = []
        scrolled = 0
        for _ in range(max_scrolls):
            for pid in extract_video_ids(page.content() if hasattr(page, "content") else ""):
                if pid not in found:
                    found.append(pid)
            if len(found) >= limit or time.time() - started > budget_seconds:
                break
            page.evaluate(f"window.scrollBy(0, {rng.randint(600, 1400)})")
            page.mouse.wheel(0, rng.randint(120, 420))
            scrolled += 1
            sleep(rng.uniform(1.2, 2.8))    # 滚动间隔随机，避免固定节拍
            text = _text_of(page)
            if _hit(text, RISK_MARKERS):
                return _result("risk_control", found[:limit], scrolled, started,
                              _hit(text, RISK_MARKERS))
        links = found[:limit]
        if links:
            return _result("ok", links, scrolled, started, "")
        if len(text) < SHELL_PAGE_CHARS:
            return _result("unrendered", [], scrolled, started, "搜索页没有渲染出结果（可能未登录或被风控）")
        return _result("empty", [], scrolled, started, "")
    finally:
        _close(opened)


def _result(status, links, scrolled, started, detail) -> dict:
    return {"status": status, "links": list(links), "found": len(links),
            "scrolled": scrolled, "seconds": round(time.time() - started, 1),
            "detail": detail}