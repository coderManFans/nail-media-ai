"""EDIT2-BR-007：自然语言计划 API、确认幂等、能力状态与手工回退。

以及前端计划编辑器/手工回退结构契约（UI 中文、无原始 JSON、按钮语义）。
全部 tmp_path + 假 provider，不联网、不触碰真实数据。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from nail_media.api.application import create_app
from nail_media.common.production_lock import production_lock
from nail_media.repository import editing_migration as migration
from nail_media.service.editing import plan_service, tool_registry as registry
from nail_media.service.editing.agent.planner import EditingPlanner
from nail_media.task import editing_worker
from nail_media.tool.llm import editing_provider

ORIGIN = {"Origin": "http://localhost:5173"}
DIGEST = "9" * 64
RECIPE = {
    "recipe_version": "1.0",
    "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "sharpen", "params": {"amount": 0.5}},
        {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 512}},
    ],
}


class FakeProvider:
    def __init__(self, responses=None, *, available=True, reason="本机未找到模型"):
        self.responses = list(responses or [])
        self.calls = []
        self.available = available
        self.reason = reason
        self.model = "qwen2.5vl:7b"

    def probe(self, model=None):
        if not self.available:
            return {"id": self.model, "available": False, "digest": None,
                    "code": "MODEL_NOT_FOUND", "reason": self.reason}
        return {"id": self.model, "available": True, "digest": DIGEST,
                "code": None, "reason": None}

    def capabilities(self):
        probe = self.probe()
        return {"models": [{"id": self.model, "role": "planner",
                            "available": probe["available"], "digest": probe["digest"],
                            "reason": probe["reason"], "code": probe["code"]}],
                "manual_fallback": True, "local_only": True,
                "budget": {"num_ctx": 8192, "input_tokens": 5000,
                           "output_tokens": 1200, "timeout_seconds": 90}}

    def generate(self, prompt, *, images=None, schema=None, model=None, num_ctx=8192,
                 max_output=1200):
        self.calls.append({"prompt": prompt, "images": list(images or [])})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def recipe_response(recipe=None, **extra):
    return {"text": json.dumps(recipe or RECIPE, ensure_ascii=False),
            "prompt_eval_count": 300, "eval_count": 80}


def add_asset(root: Path, seed=5) -> str:
    import numpy as np

    images = root / "images"
    images.mkdir(exist_ok=True)
    rng = np.random.default_rng(seed)
    arr = rng.integers(20, 230, size=(96, 96, 3), dtype="uint8")
    path = images / f"seed-{seed}.png"
    Image.fromarray(arr, "RGB").save(path, format="PNG")
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("INSERT OR REPLACE INTO crawler_assets (sha256, phash, payload) VALUES (?,?,?)",
                    (sha, "00", json.dumps({"path": str(path), "width": 96, "height": 96})))
    return sha


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "1")
    root = tmp_path / "library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    migration.migrate_phase2(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    sha = add_asset(root)
    provider = FakeProvider([recipe_response()])
    monkeypatch.setattr(plan_service, "default_provider", lambda: provider)
    client = TestClient(create_app(root))
    return {"client": client, "root": root, "sha": sha, "provider": provider,
            "monkeypatch": monkeypatch}


def post(client, path, body, headers=None):
    return client.post(path, json=body, headers=headers or ORIGIN)


# --- feature flag / write protection / validation ---------------------------

def test_plan_endpoints_are_gated_by_feature_flag_and_write_protection(api, monkeypatch):
    client, sha = api["client"], api["sha"]
    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "0")
    for method, path, body in [
        ("get", "/api/editing/models", None),
        ("post", "/api/editing/plans", {"source_sha": sha, "request_text": "裁剪"}),
        ("get", "/api/editing/plans/x", None),
        ("post", "/api/editing/plans/x/confirm", {"recipe": RECIPE, "request_key": "k"}),
    ]:
        response = client.get(path) if method == "get" else post(client, path, body)
        assert response.status_code == 503, (path, response.status_code)
        assert response.json()["detail"]["code"] == "FEATURE_DISABLED"
    assert client.get("/api/editing/capabilities").status_code == 200

    monkeypatch.setenv("NAIL_MEDIA_EDITING_ENABLED", "1")
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "0")
    body = {"source_sha": sha, "request_text": "裁剪"}
    assert post(client, "/api/editing/plans", body).status_code == 403
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    bad_origin = {"Origin": "http://evil.example"}
    assert post(client, "/api/editing/plans", body, headers=bad_origin).status_code == 403
    assert post(client, "/api/editing/plans", body, headers=ORIGIN).status_code == 202


def test_plan_input_validation_rejects_unknown_fields_and_bad_values(api):
    client, sha = api["client"], api["sha"]
    cases = [
        {"source_sha": sha, "request_text": "裁剪", "extra": 1},
        {"source_sha": sha, "request_text": ""},
        {"source_sha": sha, "request_text": "   "},
        {"source_sha": sha, "request_text": "x" * 1001},
        {"source_sha": "bad-sha", "request_text": "裁剪"},
        {"request_text": "裁剪"},
        {"source_sha": "f" * 64, "request_text": "裁剪"},
        {"source_sha": sha, "request_text": "裁剪", "parent_id": "nope"},
    ]
    for body in cases:
        response = post(client, "/api/editing/plans", body)
        assert response.status_code in (404, 422), (body, response.status_code, response.text)
    assert client.get("/api/editing/plans/does-not-exist").status_code == 404
    confirm_extra = post(client, "/api/editing/plans/does-not-exist/confirm",
                         {"recipe": RECIPE, "request_key": "k", "extra": 1})
    assert confirm_extra.status_code == 422
    confirm_empty = post(client, "/api/editing/plans/does-not-exist/confirm",
                         {"recipe": RECIPE, "request_key": ""})
    assert confirm_empty.status_code == 422


def test_models_lists_capabilities_without_credentials_and_manual_fallback(api):
    client, provider = api["client"], api["provider"]
    response = client.get("/api/editing/models")
    assert response.status_code == 200
    body = response.json()
    assert body["manual_fallback"] is True and body["local_only"] is True
    assert body["models"][0]["available"] is True
    assert body["models"][0]["digest"] == DIGEST
    assert {tool["id"] for tool in body["tools"]} >= {"smart_crop", "background_remove"}
    text = json.dumps(body, ensure_ascii=False)
    assert "http://" not in text and "11434" not in text
    for secret_key in ("password", "secret", "api_key", "access_token", "authorization"):
        assert secret_key not in text
    assert registry.validate_recipe(body["manual_template"]) == body["manual_template"]

    provider.available = False
    body = client.get("/api/editing/models").json()
    assert body["models"][0]["available"] is False
    assert body["manual_fallback"] is True
    assert registry.validate_recipe(body["manual_template"]) == body["manual_template"]


# --- create / async plan / confirm -----------------------------------------

def test_post_plan_accepts_without_executing_and_get_exposes_contract_fields(api):
    client, root, sha = api["client"], api["root"], api["sha"]
    response = post(client, "/api/editing/plans", {
        "source_sha": sha, "request_text": "把指甲裁成 1:1，锐化后导出 webp"})
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "PROPOSED" and body["id"]
    detail = client.get(f"/api/editing/plans/{body['id']}").json()
    for key in ("status", "recipe", "risk_flags", "error_code", "model_id", "skill_digest"):
        assert key in detail, key
    assert detail["status"] == "PROPOSED" and detail["recipe"] is None
    assert detail["model_id"] == "qwen2.5vl:7b" and detail["skill_digest"]
    assert detail["risk_flags"] == [] and detail["error_code"] is None
    # 不自动执行：没有任务/成品，原图未变
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        assert con.execute("SELECT COUNT(*) FROM editing_task").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM asset_derivative").fetchone()[0] == 0
    assert api["provider"].calls == []                        # 只探测能力，不在请求线程生成


def test_model_unavailable_returns_503_and_keeps_manual_path(api):
    client, provider, sha = api["client"], api["provider"], api["sha"]
    provider.available = False
    response = post(client, "/api/editing/plans", {"source_sha": sha, "request_text": "裁剪"})
    assert response.status_code == 503
    detail = response.json()["detail"]
    assert detail["code"] == "MODEL_UNAVAILABLE"
    assert "未找到" in detail["message"]
    # 手工路径仍可用：保存方案 + 提交任务 202
    recipe = post(client, "/api/editing/recipes", {"name": "手工方案", "recipe": RECIPE})
    assert recipe.status_code == 201
    task = post(client, "/api/editing/tasks", {
        "source_shas": [sha], "recipe_id": recipe.json()["id"], "request_key": "manual"})
    assert task.status_code == 202
    # 没有创建无效计划行
    with sqlite3.connect(api["root"] / "catalog.sqlite3") as con:
        assert con.execute("SELECT COUNT(*) FROM editing_plan").fetchone()[0] == 0


def test_async_plan_processing_fills_recipe_then_confirm_creates_task_idempotently(api):
    client, root, sha, provider = api["client"], api["root"], api["sha"], api["provider"]
    created = post(client, "/api/editing/plans", {
        "source_sha": sha, "request_text": "锐化后导出 webp"}).json()
    plan_id = created["id"]
    # 模拟 worker 持生产锁异步生成方案
    outcome = plan_service.process_plan(root, plan_id, planner=EditingPlanner(provider=provider))
    assert outcome["state"] == "planned"
    detail = client.get(f"/api/editing/plans/{plan_id}").json()
    assert detail["status"] == "PROPOSED"
    assert detail["recipe"] == RECIPE
    assert "manual_confirmation_required" in detail["risk_flags"]
    assert detail["model_id"] == "qwen2.5vl:7b"
    assert len(detail["skill_digest"]) == 64

    confirm = post(client, f"/api/editing/plans/{plan_id}/confirm",
                   {"recipe": RECIPE, "request_key": "confirm-1"})
    assert confirm.status_code == 202
    first = confirm.json()
    assert first["created"] is True and first["plan_status"] == "CONFIRMED"
    task_id = first["task_id"]
    assert first["status"] == "QUEUED"
    detail = client.get(f"/api/editing/plans/{plan_id}").json()
    assert detail["status"] == "CONFIRMED" and detail["task_id"] == task_id

    again = post(client, f"/api/editing/plans/{plan_id}/confirm",
                 {"recipe": RECIPE, "request_key": "confirm-1"})
    assert again.status_code == 202
    assert again.json()["created"] is False and again.json()["task_id"] == task_id
    changed = post(client, f"/api/editing/plans/{plan_id}/confirm",
                   {"recipe": {**RECIPE, "steps": [
                       RECIPE["steps"][0],
                       {"tool": "sharpen", "params": {"amount": 1.0}},
                       RECIPE["steps"][2]]}, "request_key": "confirm-1"})
    assert changed.status_code == 409
    other_key = post(client, f"/api/editing/plans/{plan_id}/confirm",
                     {"recipe": RECIPE, "request_key": "confirm-2"})
    assert other_key.status_code == 409
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        assert con.execute("SELECT COUNT(*) FROM editing_task").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM editing_run").fetchone()[0] == 1


def test_confirm_revalidates_recipe_and_source_hash_and_allows_manual_fallback(api):
    client, root, sha, provider = api["client"], api["root"], api["sha"], api["provider"]
    plan_id = post(client, "/api/editing/plans", {
        "source_sha": sha, "request_text": "裁剪"}).json()["id"]
    bad_recipe = {"recipe_version": "1.0", "steps": [{"tool": "quality_inspect", "params": {}}]}
    assert post(client, f"/api/editing/plans/{plan_id}/confirm",
                {"recipe": bad_recipe, "request_key": "k"}).status_code == 422
    assert post(client, f"/api/editing/plans/{plan_id}/confirm",
                {"recipe": {"recipe_version": "1.0", "steps": [
                    {"tool": "unknown", "params": {}}]}, "request_key": "k"}).status_code == 422

    # 模型不可用 → 异步 FAILED，但仍可用手工 recipe 确认（人工回退）
    provider.available = True
    provider.responses = [{"text": "not json", "prompt_eval_count": 10,
                           "eval_count": 2},
                          {"text": "still not json", "prompt_eval_count": 10,
                           "eval_count": 2}]
    outcome = plan_service.process_plan(root, plan_id, planner=EditingPlanner(provider=provider))
    assert outcome["state"] == "plan_failed"
    detail = client.get(f"/api/editing/plans/{plan_id}").json()
    assert detail["status"] == "INVALID"
    assert detail["error_code"] == "INVALID_MODEL_OUTPUT"
    manual = post(client, f"/api/editing/plans/{plan_id}/confirm",
                  {"recipe": RECIPE, "request_key": "manual"})
    assert manual.status_code == 202 and manual.json()["created"] is True

    second_sha = add_asset(root, seed=9)
    second = post(client, "/api/editing/plans",
                  {"source_sha": second_sha, "request_text": "裁剪"}).json()["id"]
    (root / "images" / "seed-9.png").write_bytes(b"tampered")
    conflict = post(client, f"/api/editing/plans/{second}/confirm",
                    {"recipe": RECIPE, "request_key": "manual-2"})
    assert conflict.status_code == 409
    assert client.get(f"/api/editing/plans/{second}").json()["status"] == "PROPOSED"


def test_worker_processes_plan_under_production_lock(api):
    client, root, sha = api["client"], api["root"], api["sha"]
    provider = FakeProvider([recipe_response(), recipe_response()])
    api["monkeypatch"].setattr(plan_service, "default_provider", lambda: provider)
    plan_id = post(client, "/api/editing/plans", {
        "source_sha": sha, "request_text": "裁剪"}).json()["id"]
    # 生产锁被占用 → worker 受保护等待
    with production_lock(root):
        blocked = editing_worker.run_once(root)
        assert blocked["state"] == "blocked"
        assert client.get(f"/api/editing/plans/{plan_id}").json()["recipe"] is None
    result = editing_worker.run_once(root)
    assert result["state"] == "planned" and result["plan_id"] == plan_id
    detail = client.get(f"/api/editing/plans/{plan_id}").json()
    assert detail["status"] == "PROPOSED" and detail["recipe"] == RECIPE
    # 第二次 --once 不再重复处理已有方案的计划
    again = editing_worker.run_once(root)
    assert again["state"] == "idle"


def test_plan_process_fails_closed_on_timeout_and_context_overflow(api):
    client, root, sha, provider = api["client"], api["root"], api["sha"], api["provider"]
    plan_id = post(client, "/api/editing/plans", {
        "source_sha": sha, "request_text": "裁剪"}).json()["id"]
    provider.responses = [editing_provider.EditingProviderError("TIMEOUT", "超时")]
    outcome = plan_service.process_plan(root, plan_id, planner=EditingPlanner(provider=provider))
    assert outcome["state"] == "plan_failed"
    detail = client.get(f"/api/editing/plans/{plan_id}").json()
    assert detail["status"] == "FAILED" and detail["error_code"] == "TIMEOUT"

    provider.available = True
    other = post(client, "/api/editing/plans", {
        "source_sha": sha, "request_text": "裁剪"}).json()["id"]
    provider.responses = [{"text": json.dumps(RECIPE), "prompt_eval_count": 6000,
                           "eval_count": 10}]
    outcome = plan_service.process_plan(root, other, planner=EditingPlanner(provider=provider))
    assert outcome["state"] == "plan_failed"
    detail = client.get(f"/api/editing/plans/{other}").json()
    assert detail["status"] == "FAILED" and detail["error_code"] == "CONTEXT_OVERFLOW"


# --- frontend structure contract -------------------------------------------

def test_frontend_plan_editor_api_and_chinese_status_contract():
    root = Path(__file__).resolve().parents[1]
    api_ts = (root / "frontend/src/api/editing.ts").read_text(encoding="utf-8")
    for token in ["listEditingModels", "/editing/models", "createPlan", "/editing/plans",
                  "getPlan", "/confirm", "EditingPlan", "confirmPlan"]:
        assert token in api_ts, token
    composable = (root / "frontend/src/composables/useEditing.ts").read_text(encoding="utf-8")
    for token in ["PLAN_STATUS_LABELS", "RISK_FLAG_LABELS", "MODEL_STATUS_LABELS",
                  "generatePlan", "confirmPlan", "loadEditingModels", "useManualTemplate",
                  "已受理", "生成失败", "方案无效", "已确认", "超分可能改变款式",
                  "原图分辨率偏低", "本地规划模型不可用", "使用手工模板",
                  "TIMEOUT: '处理超时'"]:
        assert token in composable, token
    view = (root / "frontend/src/views/Editing.vue").read_text(encoding="utf-8")
    assert "PlanEditor" in view and "智能方案" in view
    editor = root / "frontend/src/components/editing/PlanEditor.vue"
    assert editor.is_file()
    source = editor.read_text(encoding="utf-8")
    for token in ["自然语言", "生成方案", "使用手工模板", "确认方案并开始加工",
                  "本地规划模型不可用", "RISK_FLAG_LABELS", "本地模型可用",
                  "request_text", "PLAN_STATUS_LABELS", "maxlength=\"1000\""]:
        assert token in source, token
    # 不直接用 v-html / 不展示原始 JSON / 不展示凭证或模型 URL
    template = source.split("<template>", 1)[-1]
    assert "v-html" not in template and "JSON.stringify" not in template
    assert "http://" not in source and "11434" not in source
