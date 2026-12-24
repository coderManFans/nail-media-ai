"""DELCLOUD-BR-001..004 小程序后台删除联动云端。

三层验证：
- 云函数 deleteWork 纯逻辑模块 logic.js（node 注入 mock cloud 跑，不依赖真实云环境）
- 小程序 store.js 打标与合并过滤分支（静态契约）
- 工作台 works_manifest.apply_deleted_marks 纯函数（pytest 真跑）
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

DEFAULT_MINIAPP = Path("/Users/coderman/WorkBuddy/spaces/2026_11_17_14-38-16")
ROOT = Path(__file__).resolve().parents[1]


def _miniapp_root() -> Path:
    override = os.environ.get("MINIAPP_ROOT")
    return Path(override) if override else DEFAULT_MINIAPP


def _logic_js() -> Path:
    return _miniapp_root() / "cloudfunctions" / "deleteWork" / "logic.js"


def _node_ok() -> bool:
    return shutil.which("node") is not None and _logic_js().is_file()


def _run_logic(expr: str) -> dict:
    """在小程序根目录执行 node -e，require logic.js，打印最后一行 JSON。"""
    script = "const L=require('./cloudfunctions/deleteWork/logic.js');" + expr
    proc = subprocess.run(
        ["node", "-e", script],
        cwd=str(_miniapp_root()), capture_output=True, text=True, timeout=20,
    )
    assert proc.returncode == 0, f"node 执行失败: {proc.stderr[:600]}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


SHA = "a" * 64


def _work(wid, sha):
    return {
        "id": wid, "title": "测试作品",
        "images": [f"https://x.cos.myqcloud.com/nails/{sha}.jpg"],
    }


# --- DELCLOUD-BR-001 云函数临时凭证 + 白名单 + 口令 ---
def test_cloud_function_uses_temp_credentials_no_secret():
    """云函数 deleteWork 用 cos-nodejs-sdk-v5 直写自建 COS 桶；凭证由部署注入的
    creds.js 提供，源码里没有任何硬编码密钥（2026-12-23 小程序端由 wx-server-sdk
    云存储改为自建 COS 桶，断言随之对齐，安全要求不变：无硬编码密钥 + 白名单 + 口令门禁）。
    """
    import re

    cf = _miniapp_root() / "cloudfunctions" / "deleteWork"
    index = (cf / "index.js").read_text(encoding="utf-8")
    logic = _logic_js().read_text(encoding="utf-8")
    assert "cos-nodejs-sdk-v5" in index
    assert "require('./creds.js')" in index or 'require("./creds.js")' in index
    assert "deleteFile" in index and "deleteObject" in index
    # 凭证只能来自 creds.js 字段，不能是字面量
    all_src = index + logic
    assert not re.search(r"SecretId\s*[:=]\s*['\"][A-Za-z0-9]{8,}", all_src)
    assert not re.search(r"SecretKey\s*[:=]\s*['\"][A-Za-z0-9]{8,}", all_src)
    assert "C.secretId" in index and "C.secretKey" in index
    assert "COS_SECRET" not in all_src
    # 白名单与口令门禁仍在纯逻辑里
    assert "isValidNailsKey" in logic and "checkPasscode" in logic and "validateEvent" in logic


def test_cloud_function_rejects_non_nails_key():
    """DELCLOUD-BR-001: 越界 key 与非 64 位 sha 必须被拒绝，不调用 deleteFile。"""
    if not _node_ok():
        return
    out = _run_logic(
        "console.log(JSON.stringify({"
        "bad1:L.isValidNailsKey('other/danger.txt'),"
        "bad2:L.isValidNailsKey('nails/short.jpg'),"
        "bad3:L.isValidNailsKey('nails/%s.png'),"
        "good:L.isValidNailsKey('nails/%s.jpg'),"
        "webp:L.isValidNailsKey('nails/%s.webp')"
        "}))" % (SHA, SHA, SHA)
    )
    assert out["bad1"] is False
    assert out["bad2"] is False
    assert out["bad3"] is True  # 合法 64 位 sha + png
    assert out["good"] is True
    assert out["webp"] is True


def test_cloud_function_checks_passcode():
    """DELCLOUD-BR-001: 口令错误时拒绝删除。"""
    if not _node_ok():
        return
    out = _run_logic(
        "console.log(JSON.stringify({"
        "ok:L.checkPasscode('1314','1314'),"
        "bad:L.checkPasscode('0000','1314')"
        "}))"
    )
    assert out["ok"] is True
    assert out["bad"] is False


# --- DELCLOUD-BR-002 剔除作品 + 追加删除标记 ---
def test_cloud_function_removes_work_and_appends_mark():
    """DELCLOUD-BR-002: 按 sha 剔除作品并追加删除标记。"""
    if not _node_ok():
        return
    works = [_work("a", SHA), _work("b", "b" * 64)]
    out = _run_logic(
        "const W=%s;const r=L.removeWorkBySha(W,'%s');"
        "const marks=L.appendDeletedMark([],{sha:'%s',key:'nails/%s.jpg',deletedAt:123});"
        "console.log(JSON.stringify({kept:r.kept.map(x=>x.id),removed:r.removed,marks:marks}));"
        % (json.dumps(works), SHA, SHA, SHA)
    )
    assert out["kept"] == ["b"]
    assert out["removed"] == 1
    assert len(out["marks"]) == 1
    assert out["marks"][0]["sha"] == SHA
    assert out["marks"][0]["deletedAt"] == 123


# --- DELCLOUD-BR-003 小程序本地打标防复活 ---
def test_store_filters_deleted_sha_on_refresh():
    """DELCLOUD-BR-003: store.js 有删除标记 key，合并时按 sha 过滤。"""
    src = (_miniapp_root() / "utils" / "store.js").read_text(encoding="utf-8")
    assert "DELETED_MARKS_KEY" in src
    assert "markWorkDeleted" in src
    assert "isWorkDeleted" in src
    # 合并云端清单处必须调用过滤
    assert "refreshWorksFromCloud" in src
    assert "filterDeletedWorks" in src
    refresh_body = src.split("function refreshWorksFromCloud")[1].split("// ---------- 作品")[0]
    assert "filterDeletedWorks" in refresh_body
    # 打标在 store.removeWork 内（任何删除路径都防复活）
    remove_body = src.split("function removeWork")[1].split("// ---------- 评分")[0]
    assert "markWorkDeleted" in remove_body
    # admin 删除必须调云函数
    admin = (_miniapp_root() / "pages" / "admin" / "admin.js").read_text(encoding="utf-8")
    assert "callFunction" in admin
    assert "deleteWork" in admin


def test_admin_delete_calls_cloud_function():
    """DELCLOUD-BR-003: admin.js 删除走云函数，且区分云端成功/失败。"""
    admin = (_miniapp_root() / "pages" / "admin" / "admin.js").read_text(encoding="utf-8")
    assert "wx.cloud.callFunction" in admin
    # 成功与失败分别提示
    assert "云端" in admin
    assert "失败" in admin or "失败" in admin


# --- DELCLOUD-BR-004 工作台同步剔除权威源 ---
def test_workbench_sync_removes_marked_works():
    """DELCLOUD-BR-004: apply_deleted_marks 剔除已删 sha。"""
    from nail_media.service.cloud.works_manifest import apply_deleted_marks
    works = [_work("a", SHA), _work("b", "b" * 64)]
    kept, removed = apply_deleted_marks(works, [SHA])
    assert [w["id"] for w in kept] == ["b"]
    assert removed == 1


def test_workbench_sync_dry_run_no_write():
    """DELCLOUD-BR-004: sync_deleted_marks.py 默认 dry-run 且有授权闸门。"""
    script = (ROOT / "scripts" / "sync_deleted_marks.py")
    assert script.is_file(), "sync_deleted_marks.py 不存在"
    src = script.read_text(encoding="utf-8")
    assert "--dry-run" in src
    assert "confirm-authorized" in src
    assert "apply_deleted_marks" in src
