"""拉起 MediaCrawler 的扫码登录，只登录、不采集。

MediaCrawler 没有"仅登录"入口：`main.py` 一定会进入抓取流程。所以这里生成一个
临时的只登录脚本放进 MediaCrawler 工程目录，用该工程的 `uv run python` 执行
（复用它的依赖与浏览器配置），进程结束后立即删除脚本。

登录态本身仍然写在 MediaCrawler 的 `browser_data/<platform>_user_data_dir`，
本模块只负责启动、跟踪、取消，并从日志里给出可读提示，不读取任何 Cookie。
"""
from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path

from nail_media.service.collection import sessions

# 只登录脚本模板：复用平台 crawler 的浏览器启动、client 与登录实现，
# 登录成功后立刻关闭浏览器退出，不进入 search/detail/creator。
SCRIPT_TEMPLATE = '''"""{banner}"""
import asyncio
import sys

import config
from playwright.async_api import async_playwright
from media_platform.{module}.core import {crawler}
from media_platform.{module}.login import {login}
from tools import utils


async def main() -> int:
    # 必须显式设置平台：MediaCrawler 默认 PLATFORM="xhs"，浏览器 profile 目录
    # (USER_DATA_DIR = "%s_user_data_dir") 由它决定，漏设会把抖音登录态写进小红书目录。
    config.PLATFORM = "{code}"
    config.CRAWLER_TYPE = "search"
    config.LOGIN_TYPE = "qrcode"
    config.HEADLESS = False
    config.ENABLE_CDP_MODE = False
    crawler = {crawler}()
    async with async_playwright() as playwright:
        crawler.browser_context = await crawler.launch_browser(
            playwright.chromium, None, {user_agent}, headless=False)
        await crawler.browser_context.add_init_script(path="libs/stealth.min.js")
        crawler.context_page = await crawler.browser_context.new_page()
        await crawler.context_page.goto(crawler.index_url)
        client = await crawler.{client_factory}
        if await {pong}:
            utils.logger.info("[nail-media-login] 已经是登录状态，无需扫码")
        else:
            utils.logger.info("[nail-media-login] 等待扫码登录，请用手机 App 扫码")
            login_obj = {login}(
                login_type="qrcode",
                login_phone="",
                browser_context=crawler.browser_context,
                context_page=crawler.context_page,
                cookie_str=config.COOKIES,
            )
            await login_obj.begin()
            await client.update_cookies(
                browser_context=crawler.browser_context, urls=crawler.cookie_urls)
        ok = await {pong}
        utils.logger.info("[nail-media-login] 登录结果: %s", "成功" if ok else "失败")
        try:
            await crawler.browser_context.close()
        except Exception:
            pass
        return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
'''

ADAPTERS = {
    "xiaohongshu": {"code": "xhs", "module": "xhs", "crawler": "XiaoHongShuCrawler",
                    "login": "XiaoHongShuLogin", "client_factory": "create_xhs_client(None)",
                    "pong": "client.pong()", "user_agent": "crawler.user_agent"},
    "douyin": {"code": "dy", "module": "douyin", "crawler": "DouYinCrawler",
               "login": "DouYinLogin", "client_factory": "create_douyin_client(None)",
               "pong": "client.pong(browser_context=crawler.browser_context)",
               "user_agent": "None"},
}

# MediaCrawler 没有 TikTok 实现：TikTok 的扫码登录由我们自己的 Playwright 模块完成，
# 用同一个解释器起子进程，因此复用本模块的日志/取消/状态机制。
PY_MODULES = {
    # 扫码窗口要留够时间：默认 7 分钟，可用环境变量调整。
    "tiktok": {"module": "nail_media.tool.tiktok.tiktok_login", "timeout": 420},
}

STATE_DIR = Path("runtime/media-library/collection-logs")


def supported(platform: str) -> bool:
    return platform in ADAPTERS or platform in PY_MODULES


def script_path(project: Path, platform: str) -> Path:
    return Path(project) / f"_nail_media_login_{ADAPTERS[platform]['module']}.py"


def build_script(platform: str) -> str:
    if not supported(platform):
        raise ValueError(f"平台 {platform} 暂不支持自动登录")
    return SCRIPT_TEMPLATE.format(
        banner=f"仅登录脚本，由 nail-media-ai 生成，运行结束即删除：{platform}",
        **ADAPTERS[platform])


def state_file(platform: str) -> Path:
    return STATE_DIR / f"login-{platform}.json"


# 本进程启动过的 Popen：用它 poll() 回收子进程，否则子进程退出后会变成僵尸进程，
# os.kill(pid, 0) 仍然成功，界面就会一直显示"登录中"。
_PROCESSES: dict[str, subprocess.Popen] = {}


def _alive(pid: int) -> bool:
    """进程是否真的还在跑。僵尸进程（已退出未回收）不算在跑。"""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        stat = subprocess.run(["ps", "-p", str(pid), "-o", "stat="],
                              capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return True
    return bool(stat) and not stat.startswith("Z")


def _read_state(platform: str) -> dict:
    path = state_file(platform)
    try:
        import json
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_state(platform: str, state: dict) -> None:
    import json
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    state_file(platform).write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


def status(platform: str) -> dict:
    """正在登录？返回进程号与日志位置，供界面提示与取消。"""
    process = _PROCESSES.get(platform)
    if process is not None and process.poll() is not None:
        _PROCESSES.pop(platform, None)      # 回收子进程，避免僵尸进程被当成"仍在运行"
    state = _read_state(platform)
    pid = int(state.get("pid") or 0)
    running = bool(pid) and _alive(pid)
    if state and not running:
        # 进程已结束：清掉临时脚本与状态，避免把遗留脚本留在 MediaCrawler 工程里
        _cleanup_scripts(platform)
        _write_state(platform, {})
    return {"platform": platform, "running": running, "pid": pid if running else None,
            "started_at": state.get("started_at"), "log": state.get("log"),
            "supported": supported(platform)}


def start(platform: str, project=None, *, wait: float = 0.6) -> dict:
    """启动扫码登录。已登录或已在登录中时不重复拉起浏览器。"""
    if not supported(platform):
        raise ValueError(f"平台 {sessions.PLATFORMS.get(platform, {}).get('label', platform)} 暂不支持自动登录，"
                         "请到 MediaCrawler 目录手动扫码登录")
    current = status(platform)
    if current["running"]:
        return {"accepted": False, "reason": "登录流程已在运行", **current}
    if sessions.session_present(platform, project)[0]:
        return {"accepted": False, "reason": "该平台已是登录状态", **current}

    if platform in PY_MODULES:
        return _start_python_login(platform, project)
    root = Path(project) if project else sessions.project_dir()
    script = script_path(root, platform)
    script.write_text(build_script(platform), encoding="utf-8")
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    log = STATE_DIR / f"login-{platform}-{int(time.time())}.log"
    handle = log.open("w", encoding="utf-8")
    try:
        process = subprocess.Popen(
            ["uv", "run", "python", script.name], cwd=str(root),
            stdout=handle, stderr=subprocess.STDOUT, start_new_session=True,
        )
    except FileNotFoundError:
        handle.close()
        script.unlink(missing_ok=True)
        raise ValueError("未找到 uv 命令，请确认已安装 uv 并在 PATH 中")
    finally:
        try:
            handle.close()
        except Exception:
            pass
    _PROCESSES[platform] = process
    _write_state(platform, {"pid": process.pid, "started_at": time.time(), "log": str(log)})
    if wait:
        time.sleep(wait)
        if process.poll() is not None:
            script.unlink(missing_ok=True)
            return {"accepted": False, "reason": _failure_reason(log), **status(platform)}
    return {"accepted": True, "pid": process.pid, "log": str(log), "started_at": time.time()}


def _start_python_login(platform: str, project=None) -> dict:
    """用本仓库的解释器起一个登录子进程（目前只有 TikTok）。"""
    import sys
    spec = PY_MODULES[platform]
    profile = sessions.session_path(platform, project)
    if profile is None:
        raise ValueError(f"{platform} 未配置浏览器 profile 目录")
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    timeout = int(os.environ.get("NAIL_MEDIA_TIKTOK_LOGIN_TIMEOUT") or spec["timeout"])
    log = STATE_DIR / f"login-{platform}-{int(time.time())}.log"
    handle = log.open("w", encoding="utf-8")
    try:
        process = subprocess.Popen(
            [sys.executable, "-m", spec["module"], "--profile", str(profile),
             "--timeout", str(timeout)],
            cwd=str(sessions.REPO_ROOT), stdout=handle, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    finally:
        handle.close()
    _PROCESSES[platform] = process
    state = {"pid": process.pid, "started_at": time.time(), "log": str(log)}
    _write_state(platform, state)
    time.sleep(0.6)
    if process.poll() is not None:
        reason = _failure_reason(log)
        _write_state(platform, {})
        return {"accepted": False, "reason": reason, **status(platform)}
    return {"accepted": True, **state, "log": str(log)}


def cancel(platform: str, project=None) -> dict:
    """取消正在进行的扫码登录，并清理临时脚本。"""
    state = _read_state(platform)
    pid = int(state.get("pid") or 0)
    stopped = False
    if pid and _alive(pid):
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
            stopped = True
        except (ProcessLookupError, PermissionError):
            pass
    _PROCESSES.pop(platform, None)
    _write_state(platform, {})
    _cleanup_scripts(platform, project)
    return {"stopped": stopped, **status(platform)}


def _cleanup_scripts(platform: str, project=None) -> None:
    if not supported(platform) or platform in PY_MODULES:
        return
    root = Path(project) if project else sessions.project_dir()
    script_path(root, platform).unlink(missing_ok=True)


def _failure_reason(log: Path) -> str:
    """把日志里的关键行翻译成中文提示，不把原始日志甩给界面。"""
    try:
        tail = log.read_text(encoding="utf-8", errors="ignore")[-4000:]
    except OSError:
        return "登录进程已退出，未获取到日志"
    lowered = tail.lower()
    if "no module named" in lowered or "modulenotfounderror" in lowered:
        return "MediaCrawler 依赖缺失，请先在该目录执行 uv sync"
    if "executable doesn't exist" in lowered or "playwright install" in lowered:
        return "浏览器未安装，请在 MediaCrawler 目录执行 uv run playwright install chromium"
    if "address already in use" in lowered:
        return "浏览器调试端口被占用，请关闭其它采集进程后重试"
    if "timed out" in lowered or "timeout" in lowered:
        return "扫码超时，请重新点击“去登录”"
    return "登录进程已退出，请查看采集日志排查"