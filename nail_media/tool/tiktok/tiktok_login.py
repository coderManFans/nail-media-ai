"""TikTok 扫码登录：只登录、不采集。

MediaCrawler 没有 TikTok 实现，所以这里用我们自己的 Playwright：
打开可见浏览器到 TikTok 登录页，等用户扫码；只要 profile 里出现 `sessionid`
会话 cookie 就算成功。全程不读取 cookie 的值，只判断是否存在（与 `sessions` 一致）。
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from nail_media.tool.tiktok import tiktok_browser

SESSION_COOKIE_NAMES = ("sessionid", "sessionid_ss")


def logged_in(context) -> bool:
    """会话 cookie 存在且非空即视为已登录（不打印、不保存其值）。"""
    try:
        cookies = context.cookies()
    except Exception:
        return False
    for cookie in cookies or []:
        if cookie.get("name") in SESSION_COOKIE_NAMES and str(cookie.get("value") or ""):
            return True
    return False


def login(profile=None, *, timeout: float = 300.0, headless: bool = False,
          launcher=None, sleep=time.sleep, poll: float = 2.0,
          should_stop=None, now=time.time) -> dict:
    """等用户扫码。返回 `{"status": "success"|"timeout"|"cancelled", "seconds": ...}`。"""
    target = profile or tiktok_browser.profile_dir()
    if target is None:
        raise ValueError("未配置 TikTok 浏览器 profile 目录")
    launcher = launcher or tiktok_browser._default_launcher
    started = now()
    opened = launcher(target, headless)
    try:
        page = opened[-1]
        context = opened[-2]
        page.goto(tiktok_browser.LOGIN_URL, wait_until="domcontentloaded", timeout=45000)
        while now() - started < timeout:
            if should_stop is not None and should_stop():
                return {"status": "cancelled", "seconds": round(now() - started, 1)}
            if logged_in(context):
                return {"status": "success", "seconds": round(now() - started, 1)}
            sleep(poll)
        return {"status": "timeout", "seconds": round(now() - started, 1)}
    finally:
        tiktok_browser._close(opened)


def main() -> int:
    parser = argparse.ArgumentParser(description="TikTok 扫码登录（仅登录，不采集）")
    parser.add_argument("--profile", type=Path, default=None)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()
    result = login(args.profile, timeout=args.timeout, headless=args.headless)
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return 0 if result["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())