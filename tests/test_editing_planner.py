"""EDIT2-BR-004：Agent planner（结构化输出、上下文预算、最多一次修复、拒绝未知工具）。"""
from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from PIL import Image

from nail_media.service.editing import tool_registry as registry
from nail_media.service.editing.agent import context_builder, plan_validator, planner
from nail_media.service.editing.agent.skill_loader import SkillUnavailableError
from nail_media.tool.llm import editing_provider

RECIPE = {
    "recipe_version": "1.0",
    "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "sharpen", "params": {"amount": 0.5}},
        {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 1024}},
    ],
}
DIGEST = "d" * 64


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
        self.calls.append({"prompt": prompt, "images": list(images or []), "schema": schema,
                           "model": model, "num_ctx": num_ctx, "max_output": max_output})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def text_response(recipe=None, **extra):
    return {"text": json.dumps(recipe or RECIPE, ensure_ascii=False),
            "prompt_eval_count": extra.pop("prompt_eval_count", 500),
            "eval_count": extra.pop("eval_count", 120)}


SUMMARY = {"source_sha": "a" * 64, "width": 640, "height": 800, "format": "PNG",
           "has_face": False, "labels": ["纯色", "短甲"]}


# --- plan validator ---------------------------------------------------------

def test_plan_validator_accepts_valid_recipe_and_rejects_unknown_fields():
    recipe = plan_validator.validate_model_output(json.dumps(RECIPE))
    assert recipe == RECIPE
    with pytest.raises(plan_validator.InvalidModelOutput) as error:
        plan_validator.validate_model_output(json.dumps({**RECIPE, "extra": 1}))
    assert error.value.code == "INVALID_MODEL_OUTPUT"

    step_extra = {**RECIPE, "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "sharpen", "params": {"amount": 0.5}, "unknown": True},
        RECIPE["steps"][2],
    ]}
    with pytest.raises(plan_validator.InvalidModelOutput):
        plan_validator.validate_model_output(json.dumps(step_extra))


def test_plan_validator_rejects_unknown_tools_bad_json_and_markdown():
    unknown_tool = {**RECIPE, "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "run_shell", "params": {"cmd": "rm -rf /"}},
        RECIPE["steps"][2],
    ]}
    with pytest.raises(plan_validator.InvalidModelOutput) as error:
        plan_validator.validate_model_output(json.dumps(unknown_tool))
    assert "run_shell" in error.value.message or "未注册" in error.value.message

    for raw in ("", "{bad", "```json\n" + json.dumps(RECIPE) + "\n```", "[]", "null"):
        with pytest.raises(plan_validator.InvalidModelOutput):
            plan_validator.validate_model_output(raw)


def test_plan_validator_rejects_bad_params_and_recipe_order():
    bad_param = {**RECIPE, "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "sharpen", "params": {"amount": 9}},
        RECIPE["steps"][2],
    ]}
    with pytest.raises(plan_validator.InvalidModelOutput):
        plan_validator.validate_model_output(json.dumps(bad_param))
    missing_export = {"recipe_version": "1.0", "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "sharpen", "params": {"amount": 0.5}},
    ]}
    with pytest.raises(plan_validator.InvalidModelOutput):
        plan_validator.validate_model_output(json.dumps(missing_export))
    too_many = {"recipe_version": "1.0", "steps": [
        {"tool": "quality_inspect", "params": {}},
        *[{"tool": "sharpen", "params": {"amount": 0.5}} for _ in range(12)],
        RECIPE["steps"][2],
    ]}
    with pytest.raises(plan_validator.InvalidModelOutput):
        plan_validator.validate_model_output(json.dumps(too_many))


# --- context builder --------------------------------------------------------

def test_context_builder_drops_history_then_compresses_metrics_within_budget():
    history = [{"request": "旧需求" * 60, "recipe": RECIPE} for _ in range(6)]
    metrics = {f"metric_{index}": "很长的指标说明" * 30 for index in range(10)}
    context = context_builder.build_planner_context(
        request_text="把指甲裁成 1:1",
        source_summary=SUMMARY,
        tool_schemas=registry.recipe_schema(),
        skills=[],
        history=history,
        metrics=metrics,
        max_input_tokens=4000,
    )
    assert context["estimated_tokens"] <= 4000
    assert context["trimmed"]["dropped_history"] > 0
    assert "把指甲裁成 1:1" in context["prompt"]
    assert "只输出 JSON" in context["prompt"]
    assert "quality_inspect" in context["prompt"]
    assert "旧需求" not in context["prompt"] or context["trimmed"]["dropped_history"] == len(history)


def test_context_builder_never_drops_request_or_constraints_and_fails_closed():
    with pytest.raises(context_builder.ContextBudgetExceeded):
        context_builder.build_planner_context(
            request_text="需求" * 6000,
            source_summary=SUMMARY, tool_schemas=registry.recipe_schema(), skills=[],
            max_input_tokens=1000,
        )
    with pytest.raises(ValueError):
        context_builder.build_planner_context(
            request_text="裁剪", source_summary=SUMMARY,
            tool_schemas=registry.recipe_schema(), skills=[], max_input_tokens=9000,
            output_tokens=1200, num_ctx=8192,
        )


def test_context_builder_image_payload_resizes_and_limits_count(tmp_path):
    path = tmp_path / "big.png"
    Image.new("RGB", (4000, 3000), (20, 120, 200)).save(path, format="PNG")
    encoded = context_builder.encode_image_file(path, max_side=1024)
    assert isinstance(encoded, str) and len(encoded) > 100
    raw = base64.b64decode(encoded)
    assert len(raw) < 400_000
    with Image.open(__import__("io").BytesIO(raw)) as image:
        assert max(image.size) == 1024

    for count in (3, 4):
        with pytest.raises(context_builder.ContextBudgetExceeded):
            context_builder.limit_images([encoded] * count)
    assert len(context_builder.limit_images([encoded, encoded])) == 2
    assert context_builder.limit_images(None) == []


def test_context_builder_checks_actual_prompt_eval_count():
    assert context_builder.check_prompt_eval_count(5000, 5000) == 5000
    assert context_builder.check_prompt_eval_count(None, 5000) is None
    with pytest.raises(context_builder.ContextBudgetExceeded):
        context_builder.check_prompt_eval_count(5001, 5000)


# --- planner ----------------------------------------------------------------

def test_planner_returns_recipe_with_digests_and_only_relevant_skills(monkeypatch):
    monkeypatch.setattr(registry, "execute", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("planner 不得执行工具")))
    provider = FakeProvider([text_response()])
    instance = planner.EditingPlanner(provider=provider)
    result = instance.plan(source_summary=SUMMARY, request_text="把背景虚化一下，然后导出 webp")
    assert result["recipe"] == RECIPE
    assert result["model_id"] == "qwen2.5vl:7b"
    assert result["model_digest"] == DIGEST
    assert len(result["skill_digest"]) == 64
    assert result["attempts"] == 1
    assert [item["name"] for item in result["skills"]] == [
        "nail-editing-planner", "nail-editing-background", "nail-editing-display"]
    assert "skill_digest" in result and "risk_flags" in result
    call = provider.calls[0]
    assert "把背景虚化一下" in call["prompt"]
    assert "quality_inspect" in call["prompt"]
    assert call["num_ctx"] == 8192 and call["max_output"] == 1200
    assert "nail-editing-smart-crop" not in call["prompt"]
    assert "隐藏推理" not in json.dumps(result, ensure_ascii=False)


def test_planner_repairs_once_then_succeeds_or_fails_after_two_calls():
    bad = {"text": json.dumps({"recipe_version": "1.0", "steps": [
        {"tool": "unknown_tool", "params": {}}]}), "prompt_eval_count": 100, "eval_count": 20}
    provider = FakeProvider([bad, text_response()])
    result = planner.EditingPlanner(provider=provider).plan(
        source_summary=SUMMARY, request_text="裁剪成 1:1")
    assert result["attempts"] == 2 and result["recipe"] == RECIPE
    assert len(provider.calls) == 2
    assert "上次输出未通过校验" in provider.calls[1]["prompt"]

    provider2 = FakeProvider([bad, bad, text_response()])
    with pytest.raises(planner.PlannerError) as error:
        planner.EditingPlanner(provider=provider2).plan(
            source_summary=SUMMARY, request_text="裁剪成 1:1")
    assert error.value.code == "INVALID_MODEL_OUTPUT"
    assert len(provider2.calls) == 2


def test_planner_model_unavailable_and_timeout_fail_closed():
    unavailable = FakeProvider([], probe={"id": "qwen2.5vl:7b", "available": False,
                                          "digest": None, "code": "MODEL_NOT_FOUND",
                                          "reason": "本机未找到模型"})
    with pytest.raises(planner.PlannerError) as error:
        planner.EditingPlanner(provider=unavailable).plan(
            source_summary=SUMMARY, request_text="裁剪")
    assert error.value.code == "MODEL_UNAVAILABLE"
    assert "未找到" in error.value.message
    assert unavailable.calls == []

    timeout = FakeProvider([editing_provider.EditingProviderError("TIMEOUT", "超时")])
    with pytest.raises(planner.PlannerError) as error:
        planner.EditingPlanner(provider=timeout).plan(
            source_summary=SUMMARY, request_text="裁剪")
    assert error.value.code == "TIMEOUT"


def test_planner_checks_actual_prompt_eval_count_and_limits_images():
    overflow = FakeProvider([text_response(prompt_eval_count=6000)])
    with pytest.raises(planner.PlannerError) as error:
        planner.EditingPlanner(provider=overflow).plan(
            source_summary=SUMMARY, request_text="裁剪")
    assert error.value.code == "CONTEXT_OVERFLOW"
    assert len(overflow.calls) == 1

    provider = FakeProvider([text_response()])
    images = ["aGVsbG8=", "d29ybGQ=", "dGhpcmQ="]
    with pytest.raises(planner.PlannerError) as error:
        planner.EditingPlanner(provider=provider).plan(
            source_summary=SUMMARY, request_text="裁剪", images=images)
    assert error.value.code == "CONTEXT_OVERFLOW"
    assert provider.calls == []


def test_planner_manual_template_is_always_valid_and_risk_flags_are_reported():
    manual = planner.EditingPlanner.manual_template()
    assert registry.validate_recipe(manual) == manual
    provider = FakeProvider([text_response({**RECIPE, "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "super_resolution", "params": {"scale": 2}},
        RECIPE["steps"][2],
    ]})])
    result = planner.EditingPlanner(provider=provider).plan(
        source_summary={**SUMMARY, "width": 200, "height": 200},
        request_text="放大成 2 倍")
    assert "upscale_may_change_style" in result["risk_flags"]
    assert "low_resolution" in result["risk_flags"]
    assert [s["tool"] for s in result["recipe"]["steps"]] == [
        "quality_inspect", "super_resolution", "display_export"]


def test_planner_skill_unavailable_is_fail_closed(tmp_path):
    instance = planner.EditingPlanner(provider=FakeProvider([text_response()]),
                                       skills_root=tmp_path / "no-skills")
    with pytest.raises(planner.PlannerError) as error:
        instance.plan(source_summary=SUMMARY, request_text="裁剪")
    assert error.value.code == "SKILL_UNAVAILABLE"
