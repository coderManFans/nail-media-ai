"""从日常 Chrome 导入 TikTok 登录态：只读、只导 TikTok 白名单、不落明文日志。"""
import hashlib
import json
import os
import stat
import sys
import types

import pytest

from nail_media.tool.tiktok import tiktok_session_import as importer


def encrypt(value: str, key: bytes, host: str = ".tiktok.com") -> bytes:
    """按 Chrome 的方式构造一个密文（含 Chrome 130+ 的 host 前缀）。"""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    plain = hashlib.sha256(host.encode()).digest() + value.encode()
    pad = 16 - len(plain) % 16
    plain += bytes([pad]) * pad
    encryptor = Cipher(algorithms.AES(key), modes.CBC(b" " * 16)).encryptor()
    return b"v10" + encryptor.update(plain) + encryptor.finalize()


def test_decrypts_chrome_130_payload_with_the_host_prefix():
    key = importer.derive_key(b"secret")
    token = importer.decrypt_value(encrypt("abc123", key), key, ".tiktok.com")
    assert token == "abc123"


def test_key_derivation_matches_chromes_parameters():
    key = importer.derive_key(b"secret")
    assert len(key) == 16
    # 同样的入参必须同样输出（PBKDF2-SHA1 / saltysalt / 1003）
    assert key == hashlib.pbkdf2_hmac("sha1", b"secret", b"saltysalt", 1003, 16)


def seed_db(tmp_path, key, rows):
    import sqlite3
    db = tmp_path / "Cookies"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE cookies (host_key TEXT, name TEXT, encrypted_value BLOB, "
                "path TEXT, expires_utc INTEGER, is_secure INTEGER, is_httponly INTEGER)")
    for host, name, value, expires in rows:
        con.execute("INSERT INTO cookies VALUES (?,?,?,?,?,?,?)",
                    (host, name, encrypt(value, key, host) if value else b"", "/", expires, 1, 1))
    con.commit()
    con.close()
    return db


def future():
    return int((__import__("time").time() + 3600 + importer.CHROME_EPOCH_OFFSET) * 1e6)


def test_only_tiktok_whitelisted_live_cookies_are_imported(tmp_path):
    key = importer.derive_key(b"secret")
    db = seed_db(tmp_path, key, [
        (".tiktok.com", "sessionid", "s3cr3t", future()),
        (".tiktok.com", "sessionid_ss", "s3cr3t2", future()),
        (".tiktok.com", "odin_tt", "not-whitelisted", future()),
        (".xiaohongshu.com", "web_session", "other-site", future()),
        (".tiktok.com", "msToken", "already-expired",
         int((__import__("time").time() - 3600 + importer.CHROME_EPOCH_OFFSET) * 1e6)),
    ])
    cookies = importer.read_cookies(db, key=key)
    names = {c["name"] for c in cookies}
    assert names == {"sessionid", "sessionid_ss"}
    assert all(c["domain"].endswith("tiktok.com") for c in cookies)
    assert importer.has_session(cookies)


def test_session_detection_needs_a_non_empty_sessionid():
    assert importer.has_session([{"name": "sessionid", "value": "x"}])
    assert not importer.has_session([{"name": "msToken", "value": "x"}])
    assert not importer.has_session([{"name": "sessionid", "value": ""}])


def test_jar_is_written_with_owner_only_permissions(tmp_path):
    path = importer.save_jar([{"name": "sessionid", "value": "x"}], tmp_path / "jar.json")
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert importer.load_jar(path)[0]["name"] == "sessionid"


def test_missing_chrome_database_is_reported_not_swallowed(tmp_path):
    with pytest.raises(FileNotFoundError):
        importer.read_cookies(tmp_path / "nope.db", key=b"0" * 16)


def test_injection_uses_the_collection_profile_only(tmp_path, monkeypatch):
    from nail_media.tool.tiktok import tiktok_browser
    added = {}

    class FakeContext:
        def add_cookies(self, cookies):
            added["cookies"] = cookies

        def cookies(self):
            return added.get("cookies", [])

        def close(self):
            pass

    monkeypatch.setattr(tiktok_browser, "_close", lambda opened: None)
    count = importer.inject([{"name": "sessionid", "value": "x"}],
                            profile=tmp_path / "profile",
                            launcher=lambda p, h: (None, FakeContext(), None))
    assert count == 1 and added["cookies"][0]["name"] == "sessionid"
    assert (tmp_path / "profile").exists()
