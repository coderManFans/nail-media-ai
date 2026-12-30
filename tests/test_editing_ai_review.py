"""EDIT2-BR-006：AI 质量评审（原图/成品对比、风险标记、不自动批准）。"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from PIL import Image

from nail_media.repository import editing_migration as migration
from nail_media.repository.asset_derivatives import AssetDerivatives
from nail_media.service.editing import executor, quality_gate
from nail_media.service.editing.agent import reviewer
from nail_media.service.editing.editing_service import EditingService
from nail_media.tool.llm import editing_provider

DIGEST = "e" * 64
RECIPE = {
    "recipe_version": "1.0",
    "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "sharpen", "params": {"amount": 0.5}},
        {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 512}},
    ],
}


class FakeProvider:
    def __init__(self, responses=None, *, probe=None, model="qwen2.5vl:7b"):
        self.responses = list(responses or [])
        self.calls = []
        self.model = model
        self._probe = probe or {"id": model, "available": True, "digest": DIGEST,
                                "code": None, "reason": None}

    def probe(self, model=None):
        return dict(self._probe)

    def generate(self, prompt, *, images=None, schema=None, model=None, num_ctx=8192,
                 max_output=1200):
        self.calls.append({"prompt": prompt, "images": list(images or []), "schema": schema})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def review_response(payload=None, **extra):
    payload = payload if payload is not None else {
        "risk_flags": ["颜色可能轻微偏移", "构图偏紧"],
        "recommendation": "建议人工对比原图确认颜色与甲型，再决定是否批准",
    }
    return {"text": json.dumps(payload, ensure_ascii=False),
            "prompt_eval_count": extra.pop("prompt_eval_count", 600),
            "eval_count": extra.pop("eval_count", 80)}


def make_images(tmp_path):
    original = tmp_path / "original.png"
    derivative = tmp_path / "derivative.webp"
    Image.new("RGB", (160, 200), (120, 80, 70)).save(original, format="PNG")
    Image.new("RGB", (160, 200), (118, 82, 72)).save(derivative, format="WEBP")
    return original, derivative


# --- reviewer ---------------------------------------------------------------

def test_reviewer_compares_original_and_derivative_and_returns_risks_only(tmp_path):
    original, derivative = make_images(tmp_path)
    provider = FakeProvider([review_response()])
    result = reviewer.AIReviewer(provider=provider).review(
        original_path=original, derivative_path=derivative,
        metrics={"width": 160, "height": 200, "blur": 12.3})
    assert result["status"] == "OK"
    assert result["risk_flags"] == ["颜色可能轻微偏移", "构图偏紧"]
    assert "人工" in result["recommendation"]
    assert result["model_digest"] == DIGEST
    assert len(result["skill_digest"]) == 64
    assert result["attempts"] == 1
    call = provider.calls[0]
    assert len(call["images"]) == 2
    assert "禁止自动审核" in call["prompt"] or "不得自动" in call["prompt"]
    assert "原图" in call["prompt"] and "成品" in call["prompt"]
    assert call["schema"]["required"] == ["risk_flags", "recommendation"]
    # 不包含审核状态字段，不自动批准
    assert "review_status" not in result and "APPROVED" not in json.dumps(result, ensure_ascii=False)
    # 不保存/不返回隐藏推理
    assert "thinking" not in result and "隐藏推理" not in json.dumps(result, ensure_ascii=False)


def test_reviewer_rejects_output_that_attempts_auto_approval(tmp_path):
    original, derivative = make_images(tmp_path)
    bad = review_response({"risk_flags": [], "recommendation": "通过", "review_status": "APPROVED"})
    provider = FakeProvider([bad, bad])
    result = reviewer.AIReviewer(provider=provider).review(
        original_path=original, derivative_path=derivative)
    assert result["status"] == "BLOCKED"
    assert result["error_code"] == "INVALID_MODEL_OUTPUT"
    assert result["risk_flags"]
    assert len(provider.calls) == 2
    assert "review_status" not in result


def test_reviewer_repairs_once_then_succeeds(tmp_path):
    original, derivative = make_images(tmp_path)
    provider = FakeProvider([{"text": "not json", "prompt_eval_count": 100},
                             review_response()])
    result = reviewer.AIReviewer(provider=provider).review(
        original_path=original, derivative_path=derivative)
    assert result["status"] == "OK" and result["attempts"] == 2
    assert len(provider.calls) == 2
    assert "上次输出未通过校验" in provider.calls[1]["prompt"]


def test_reviewer_model_unavailable_timeout_and_skill_unavailable_fail_closed(tmp_path):
    original, derivative = make_images(tmp_path)
    unavailable = FakeProvider([], probe={"id": "qwen2.5vl:7b", "available": False,
                                          "digest": None, "code": "MODEL_NOT_FOUND",
                                          "reason": "本机未找到模型"})
    result = reviewer.AIReviewer(provider=unavailable).review(
        original_path=original, derivative_path=derivative)
    assert result["status"] == "BLOCKED" and result["error_code"] == "MODEL_UNAVAILABLE"
    assert "ai_review_unavailable" in result["risk_flags"]
    assert "人工" in result["recommendation"]
    assert unavailable.calls == []

    timeout = FakeProvider([editing_provider.EditingProviderError("TIMEOUT", "超时")])
    result = reviewer.AIReviewer(provider=timeout).review(
        original_path=original, derivative_path=derivative)
    assert result["status"] == "BLOCKED" and result["error_code"] == "TIMEOUT"

    missing_skill = reviewer.AIReviewer(provider=FakeProvider([review_response()]),
                                        skills_root=tmp_path / "missing")
    result = missing_skill.review(original_path=original, derivative_path=derivative)
    assert result["status"] == "BLOCKED" and result["error_code"] == "SKILL_UNAVAILABLE"


def test_reviewer_budget_and_invalid_input_images(tmp_path):
    original, derivative = make_images(tmp_path)
    provider = FakeProvider([review_response(prompt_eval_count=9999)])
    result = reviewer.AIReviewer(provider=provider).review(
        original_path=original, derivative_path=derivative)
    assert result["status"] == "BLOCKED" and result["error_code"] == "CONTEXT_OVERFLOW"
    assert len(provider.calls) == 1

    missing = reviewer.AIReviewer(provider=FakeProvider([review_response()])).review(
        original_path=tmp_path / "missing.png", derivative_path=derivative)
    assert missing["status"] == "BLOCKED" and missing["error_code"] == "INVALID_IMAGE"


def test_reviewer_prompt_stays_within_budget_with_large_metrics(tmp_path):
    original, derivative = make_images(tmp_path)
    provider = FakeProvider([review_response()])
    metrics = {f"key_{i}": "很长的指标说明" * 80 for i in range(30)}
    result = reviewer.AIReviewer(provider=provider).review(
        original_path=original, derivative_path=derivative, metrics=metrics)
    assert result["status"] == "OK"
    call = provider.calls[0]
    assert "已压缩" in call["prompt"] or "指标" in call["prompt"]
    assert len(call["prompt"]) < 20000


# --- quality gate integration ----------------------------------------------

def test_quality_gate_merges_ai_review_without_auto_approval():
    report = {"ok": True, "warnings": ["已有提示"], "checks": [], "metrics": {},
              "failures": []}
    review = {"status": "OK", "risk_flags": ["构图偏紧"], "recommendation": "请人工复核",
              "model_id": "qwen2.5vl:7b", "model_digest": DIGEST, "skill_digest": "f" * 64,
              "attempts": 1, "review_status": "APPROVED", "approved": True,
              "hidden": "不应保留"}
    merged = quality_gate.apply_ai_review(report, review)
    assert merged["ok"] is True
    assert report.get("ai_review") is None               # 不修改原对象
    assert "review_status" not in merged and "review_status" not in merged["ai_review"]
    assert "approved" not in merged["ai_review"] and "hidden" not in merged["ai_review"]
    assert merged["ai_review"]["risk_flags"] == ["构图偏紧"]
    assert "构图偏紧" in " ".join(merged["warnings"])
    assert "请人工复核" in " ".join(merged["warnings"])

    blocked = quality_gate.apply_ai_review(report, {
        "status": "BLOCKED", "error_code": "MODEL_UNAVAILABLE",
        "risk_flags": ["ai_review_unavailable"], "recommendation": "模型不可用，请人工复核"})
    assert blocked["ok"] is True                          # AI 不可用不伪造通过也不伪造成硬失败
    assert blocked["ai_review"]["status"] == "BLOCKED"
    assert any("AI" in item for item in blocked["warnings"])


# --- executor integration ---------------------------------------------------

def _library(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    image = Image.new("RGB", (96, 96), (140, 90, 80))
    images = root / "images"
    images.mkdir()
    path = images / "seed.png"
    image.save(path, format="PNG")
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("INSERT INTO crawler_assets (sha256, phash, payload) VALUES (?,?,?)",
                    (sha, "00", json.dumps({"path": str(path), "width": 96, "height": 96})))
    service = EditingService(root)
    recipe = service.create_recipe("基础", RECIPE)
    task = service.create_task([sha], recipe["id"], "review-task")
    return root, service, sha, task["runs"][0]


def test_executor_ai_review_records_risks_but_derivative_stays_pending(tmp_path):
    root, service, sha, run_id = _library(tmp_path)
    calls = []

    def fake_reviewer(*, original_path, derivative_path, metrics=None):
        calls.append((original_path, derivative_path))
        return {"status": "OK", "risk_flags": ["颜色可能轻微偏移"],
                "recommendation": "请人工对比原图确认颜色",
                "model_id": "qwen2.5vl:7b", "model_digest": DIGEST,
                "skill_digest": "a" * 64, "attempts": 1}

    result = executor.execute_run(root, run_id, ai_reviewer=fake_reviewer)
    assert result["status"] == "SUCCEEDED"
    assert len(calls) == 1 and Path(calls[0][0]).is_file() and Path(calls[0][1]).is_file()
    derivative = AssetDerivatives(root / "catalog.sqlite3").get(result["derivative_id"])
    assert derivative["review_status"] == "PENDING"
    assert derivative["reviewed_at"] is None
    ai = derivative["quality_report"]["ai_review"]
    assert ai["status"] == "OK"
    assert ai["risk_flags"] == ["颜色可能轻微偏移"]
    assert "颜色可能轻微偏移" in " ".join(derivative["quality_report"]["warnings"])
    # 不改变人工审核/发布状态
    assert derivative["quality_report"]["ai_review"].get("review_status") is None


def test_executor_survives_reviewer_exception_and_marks_review_blocked(tmp_path):
    root, service, sha, run_id = _library(tmp_path)

    def broken_reviewer(**kwargs):
        raise RuntimeError("reviewer crashed")

    result = executor.execute_run(root, run_id, ai_reviewer=broken_reviewer)
    assert result["status"] == "SUCCEEDED"
    derivative = AssetDerivatives(root / "catalog.sqlite3").get(result["derivative_id"])
    assert derivative["review_status"] == "PENDING"
    ai = derivative["quality_report"]["ai_review"]
    assert ai["status"] == "BLOCKED"
    assert ai["error_code"] == "REVIEWER_ERROR"
    assert "ai_review_unavailable" in ai["risk_flags"]
    assert any("AI" in item for item in derivative["quality_report"]["warnings"])
