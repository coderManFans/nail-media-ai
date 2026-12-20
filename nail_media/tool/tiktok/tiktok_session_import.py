"""把本机日常 Chrome 里已有的 TikTok 登录态导入采集专用 profile。

什么时候用：不想在采集浏览器里再扫一次码，而日常 Chrome 已经登录了 TikTok。

做法（全程只读 Chrome，不改它的任何文件）：
1. 复制 Chrome 的 `Cookies` 数据库到临时文件（Chrome 运行中也能读，避免锁库）；
2. 用 macOS Keychain 里的 "Chrome Safe Storage" 派生密钥解密 cookie 值
   （PBKDF2-SHA1 / saltysalt / 1003 轮 / AES-128-CBC / IV 全空格）；
3. 只保留 TikTok 域名下、名字在白名单里的 cookie；
4. 写成 `runtime/media-library/tiktok-session.json`（权限 0600），
   再注入采集专用 profile（写进它自己的 Cookies 库，供 `sessions` 判定登录态）。

不打印、不落日志任何一个 cookie 值。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path

#: 只导入这些 cookie：TikTok 的会话与设备标识，够用且不夹带其它平台的凭据。
ALLOWED_NAMES = {
    "sessionid", "sessionid_ss", "sid_guard", "sid_tt", "sid_ucp_v1", "ssid_ucp_v1",
    "uid_tt", "uid_tt_ss", "multi_sids", "msToken", "ttwid", "tt_csrf_token",
    "s_v_web_id", "passport_auth_status", "passport_auth_status_ss",
    "store-idc", "store-country-code", "store-country-sign",
    "tt-target-idc", "tt-target-idc-sign", "tt_session_tlb_tag", "tt_chain_token",
}

#: Chrome 时间戳基准：1601-01-01 到 1970-01-01 的秒数。
CHROME_EPOCH_OFFSET = 11644473600
CHROME_EXE = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
JAR_PATH = Path("runtime/media-library/tiktok-session.json")


def chrome_cookies_path(profile: str = "Default") -> Path:
    return (Path.home() / "Library" / "Application Support" / "Google" / "Chrome"
            / profile / "Cookies")


def _keychain_secret() -> bytes:
    """macOS Keychain 里的 Chrome 加密口令（读取本身不会修改 Keychain）。"""
    out = subprocess.run(["security", "find-generic-password", "-w",
                          "-s", "Chrome Safe Storage", "-a", "Chrome"],
                         capture_output=True, text=True, timeout=20)
    if out.returncode != 0 or not out.stdout.strip():
        raise PermissionError("无法从钥匙串读取 Chrome 加密口令（需要允许访问“Chrome Safe Storage”）")
    return out.stdout.strip().encode()


def derive_key(secret: bytes, iterations: int = 1003, length: int = 16) -> bytes:
    return hashlib.pbkdf2_hmac("sha1", secret, b"saltysalt", iterations, length)


def decrypt_value(encrypted: bytes, key: bytes, host_key: str = "") -> str:
    """解密 Chrome 的 `v10`/`v11` cookie 值。

    Chrome 130+ 会在明文前加 32 字节 `SHA256(host_key)` 前缀，这里按需剥掉。
    """
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    if not encrypted:
        return ""
    if encrypted[:3] in (b"v10", b"v11"):
        payload = encrypted[3:]
    else:
        return encrypted.decode("utf-8", "ignore")
    decryptor = Cipher(algorithms.AES(key), modes.CBC(b" " * 16)).decryptor()
    plain = decryptor.update(payload) + decryptor.finalize()
    pad = plain[-1] if plain else 0
    if 0 < pad <= 16:
        plain = plain[:-pad]
    prefix = hashlib.sha256(host_key.encode()).digest()
    if plain.startswith(prefix):
        plain = plain[len(prefix):]
    return plain.decode("utf-8", "ignore")


def read_cookies(db_path: Path | None = None, *, key: bytes | None = None) -> list[dict]:
    """读取并解密 TikTok 会话 cookie；返回 Playwright `add_cookies` 兼容的结构。"""
    source = Path(db_path) if db_path else chrome_cookies_path()
    if not source.exists():
        raise FileNotFoundError(f"找不到 Chrome 的 Cookies 数据库：{source}")
    key = key or derive_key(_keychain_secret())
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "Cookies"
        shutil.copy2(source, copy)
        con = sqlite3.connect(f"file:{copy}?mode=ro", uri=True)
        try:
            rows = con.execute(
                "SELECT host_key, name, encrypted_value, path, expires_utc, is_secure, is_httponly "
                "FROM cookies WHERE host_key LIKE '%tiktok.com' OR host_key LIKE '%tiktokw.us%'"
            ).fetchall()
        finally:
            con.close()
    cookies = []
    for host, name, encrypted, path, expires, secure, httponly in rows:
        if name not in ALLOWED_NAMES:
            continue
        value = decrypt_value(encrypted or b"", key, host)
        if not value:
            continue
        expires_at = float(expires) / 1e6 - CHROME_EPOCH_OFFSET if expires else -1
        if expires_at > 0 and expires_at < time.time():
            continue                                  # 过期的不导入
        cookies.append({"name": name, "value": value, "domain": host, "path": path or "/",
                        "expires": expires_at, "secure": bool(secure) or True,
                        "httpOnly": bool(httponly), "sameSite": "None"})
    return cookies


def has_session(cookies) -> bool:
    return any(c["name"] in ("sessionid", "sessionid_ss") and c["value"] for c in cookies)


def save_jar(cookies, path: Path | None = None) -> Path:
    """把会话写到本地 json（0600）。里面是凭据，不能让其它用户读到。"""
    target = Path(path) if path else JAR_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"saved_at": time.time(), "cookies": cookies},
                                 ensure_ascii=False), encoding="utf-8")
    os.chmod(target, 0o600)
    return target


def load_jar(path: Path | None = None) -> list[dict]:
    target = Path(path) if path else JAR_PATH
    try:
        return json.loads(target.read_text(encoding="utf-8")).get("cookies") or []
    except (OSError, ValueError):
        return []


def inject(cookies, profile=None, *, launcher=None) -> int:
    """把 cookie 写进采集专用 profile（由浏览器自己落盘，之后 `sessions` 就能判定）。"""
    from nail_media.tool.tiktok import tiktok_browser
    target = profile or tiktok_browser.profile_dir()
    if target is None:
        raise ValueError("未配置 TikTok 浏览器 profile 目录")
    Path(target).mkdir(parents=True, exist_ok=True)
    opened = (launcher or tiktok_browser._default_launcher)(target, True)
    try:
        context = opened[-2]
        context.add_cookies(cookies)
        context.cookies()          # 触发一次读取，确保 Chromium 已接收
    finally:
        tiktok_browser._close(opened)
    return len(cookies)


def main() -> int:
    parser = argparse.ArgumentParser(description="从本机 Chrome 导入 TikTok 登录态（只读 Chrome）")
    parser.add_argument("--db", type=Path, default=None)
    parser.add_argument("--no-inject", action="store_true", help="只写会话文件，不注入采集 profile")
    args = parser.parse_args()
    cookies = read_cookies(args.db)
    if not has_session(cookies):
        print(json.dumps({"status": "no_session",
                          "hint": "本机 Chrome 里没有 TikTok 的 sessionid，请在浏览器里登录后再试"},
                         ensure_ascii=False))
        return 1
    jar = save_jar(cookies)
    injected = 0 if args.no_inject else inject(cookies)
    print(json.dumps({"status": "ok", "cookies": len(cookies), "injected": injected,
                      "jar": str(jar)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())