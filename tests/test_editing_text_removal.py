"""EDIT1-BR-012：去除图片文字（text_removal）。

自动模式删除 OCR 识别到的全部文字（含教程字幕/文案），与 watermark_removal 的保守关键词策略分开；
单元测试全部使用 tmp_path + 合成图片 + 注入的假 OCR；真实 OCR 烟测在不可用/无素材时 skip。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from nail_media.model import editing_schema as schema
from nail_media.service.editing import tool_registry as registry
from nail_media.tool.media.editing import text_removal
from nail_media.tool.media.editing.common import ToolContext
from nail_media.tool.vision import ocr

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "sdd/changes/active/CHG-20261223-001-media-editing/contracts"


def textured_image(width=160, height=200, mode="RGB", seed=9) -> Image.Image:
    rng = np.random.default_rng(seed)
    noise = rng.integers(0, 255, size=(height, width, 3), dtype=np.uint8)
    yy = np.linspace(0, 110, height, dtype=np.float32)[:, None, None]
    arr = np.clip(noise.astype(np.float32) * 0.55 + yy, 0, 255).astype(np.uint8)
    image = Image.fromarray(arr, "RGB")
    if mode == "RGBA":
        alpha = np.full((height, width), 190, dtype=np.uint8)
        alpha[:8, :] = 255
        image = Image.fromarray(np.dstack([np.asarray(image), alpha]), "RGBA")
    return image


def draw_box(image: Image.Image, x: int, y: int, w: int, h: int, color=(10, 10, 10)) -> Image.Image:
    copy = image.copy()
    ImageDraw.Draw(copy).rectangle([x, y, x + w - 1, y + h - 1], fill=color)
    return copy


def make_artifact(tmp_path: Path, image: Image.Image, name="input.png"):
    lib = tmp_path / "media-library"
    (lib / "images").mkdir(parents=True, exist_ok=True)
    rel = f"images/{name}"
    path = lib / rel
    image.save(path, format="PNG")
    artifact = schema.ImageArtifact(
        relative_path=rel, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        width=image.width, height=image.height, mime="image/png")
    ctx = ToolContext(root=lib, work_dir=lib / "derivatives" / ("a" * 64) / "run1", step_no=1)
    return lib, artifact, ctx, path


def diff_count(a: Image.Image, b: Image.Image, box: tuple[int, int, int, int] | None = None) -> int:
    arr_a = np.asarray(a.convert("RGB"), dtype="int16")
    arr_b = np.asarray(b.convert("RGB"), dtype="int16")
    diff = np.abs(arr_a - arr_b).max(axis=2)
    if box is not None:
        x, y, w, h = box
        diff = diff[y:y + h, x:x + w]
    return int((diff > 0).sum())


# ---------------------------------------------------------------------------
# 注册表 / 契约 / 校验
# ---------------------------------------------------------------------------

def test_text_removal_registered_with_contract_and_capabilities():
    ids = [spec.id for spec in registry.specs()]
    assert ids == ["quality_inspect", "crop", "resize", "sharpen", "denoise",
                   "super_resolution", "watermark_removal", "text_removal",
                   "smart_crop", "background_blur", "background_remove", "display_export"]
    assert len(ids) == 12
    caps = {item["id"]: item for item in registry.capabilities()}
    assert caps["text_removal"]["resource_class"] == "cpu"
    assert caps["text_removal"]["timeout_seconds"] == 60
    contract = json.loads((CONTRACTS / "recipe.schema.json").read_text(encoding="utf-8"))
    contract.pop("$schema", None)
    assert registry.recipe_schema() == contract
    spec = registry.TOOLS["text_removal"].spec
    assert spec.params_schema["properties"]["min_confidence"]["minimum"] == 0
    assert spec.params_schema["properties"]["min_confidence"]["maximum"] == 1


def test_text_removal_recipe_rules_and_duplicates():
    recipe = {
        "recipe_version": "1.0",
        "steps": [
            {"tool": "quality_inspect", "params": {}},
            {"tool": "text_removal", "params": {"mode": "auto", "min_confidence": 0.5}},
            {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 1024}},
        ],
    }
    assert registry.validate_recipe(recipe)["steps"][1]["params"]["min_confidence"] == 0.5
    duplicate = {"recipe_version": "1.0", "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "text_removal", "params": {"mode": "auto"}},
        {"tool": "text_removal", "params": {"mode": "region", "x": 0, "y": 0,
                                            "width": 20, "height": 20}},
        {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 1024}},
    ]}
    with pytest.raises(schema.RecipeError, match="text_removal"):
        registry.validate_recipe(duplicate)
    bad = {"recipe_version": "1.0", "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "text_removal", "params": {"mode": "auto", "min_confidence": 1.5}},
        {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 1024}},
    ]}
    with pytest.raises(schema.RecipeError):
        registry.validate_recipe(bad)


def test_text_removal_params_validation(tmp_path):
    lib, artifact, ctx, _ = make_artifact(tmp_path, textured_image(100, 100))
    for params in [
        {"mode": "magic"},
        {"mode": "auto", "padding": 65},
        {"mode": "auto", "radius": 0},
        {"mode": "auto", "min_confidence": -0.1},
        {"mode": "auto", "min_confidence": 1.1},
        {"mode": "region"},
        {"mode": "region", "x": -1, "y": 0, "width": 20, "height": 20},
        {"mode": "auto", "unknown": 1},
    ]:
        result = registry.execute("text_removal", ctx, artifact, params)
        assert result.status == "FAILED" and result.error_code == "INVALID_PARAMS", params


# ---------------------------------------------------------------------------
# 自动 / 手动 / 跳过 / 不可用
# ---------------------------------------------------------------------------

def test_auto_removes_all_text_boxes_above_confidence_and_keeps_rest(tmp_path, monkeypatch):
    image = textured_image()
    image = draw_box(image, 40, 80, 80, 14)     # 画面中央教程字幕
    image = draw_box(image, 30, 170, 100, 12)   # 底部字幕
    image = draw_box(image, 10, 10, 40, 12)     # 低置信度噪点框
    lib, artifact, ctx, _ = make_artifact(tmp_path, image)
    boxes = [
        {"text": "先涂底色再照灯", "confidence": 0.88, "x": 40, "y": 80, "width": 80, "height": 14},
        {"text": "然后画法式边", "confidence": 0.92, "x": 30, "y": 170, "width": 100, "height": 12},
        {"text": "抖动噪点", "confidence": 0.18, "x": 10, "y": 10, "width": 40, "height": 12},
    ]
    monkeypatch.setattr(text_removal, "text_boxes", lambda path: boxes)
    result = registry.execute("text_removal", ctx, artifact, {"mode": "auto", "padding": 4, "radius": 3})
    assert result.status == "SUCCEEDED", result.message
    assert result.metrics["boxes_removed"] == 2
    assert result.metrics["text_lines"] == 3
    assert result.metrics["mode"] == "auto"
    out = Image.open(lib / result.artifact.relative_path)
    assert out.size == image.size
    assert diff_count(image, out, (36, 76, 88, 22)) > 200
    assert diff_count(image, out, (26, 166, 108, 20)) > 200
    # 低置信度框与远离文字区域保持原样
    assert diff_count(image, out, (10, 10, 40, 12)) == 0
    assert diff_count(image, out, (0, 120, 30, 40)) == 0


def test_min_confidence_filters_boxes(tmp_path, monkeypatch):
    image = textured_image()
    image = draw_box(image, 20, 30, 60, 12)
    image = draw_box(image, 20, 100, 60, 12)
    lib, artifact, ctx, _ = make_artifact(tmp_path, image)
    boxes = [
        {"text": "高置信度", "confidence": 0.9, "x": 20, "y": 30, "width": 60, "height": 12},
        {"text": "中置信度", "confidence": 0.5, "x": 20, "y": 100, "width": 60, "height": 12},
    ]
    monkeypatch.setattr(text_removal, "text_boxes", lambda path: boxes)
    default = registry.execute("text_removal", ctx, artifact, {"mode": "auto", "padding": 2})
    assert default.metrics["boxes_removed"] == 2
    strict = registry.execute("text_removal", ctx, artifact, {"mode": "auto", "padding": 2,
                                                              "min_confidence": 0.8})
    assert strict.status == "SUCCEEDED"
    assert strict.metrics["boxes_removed"] == 1
    out = Image.open(lib / strict.artifact.relative_path)
    assert diff_count(image, out, (18, 28, 64, 16)) > 100
    assert diff_count(image, out, (18, 98, 64, 16)) == 0


def test_no_text_or_all_below_confidence_is_skipped(tmp_path, monkeypatch):
    image = textured_image()
    lib, artifact, ctx, _ = make_artifact(tmp_path, image)
    cases = [
        [],
        [{"text": "低置信度", "confidence": 0.1, "x": 20, "y": 20, "width": 40, "height": 12}],
    ]
    for boxes in cases:
        monkeypatch.setattr(text_removal, "text_boxes", lambda path, b=boxes: b)
        result = registry.execute("text_removal", ctx, artifact, {"mode": "auto"})
        assert result.status == "SKIPPED"
        assert result.artifact == artifact
        assert result.metrics["boxes_removed"] == 0
        assert "文字" in result.metrics["reason"]


def test_auto_without_ocr_backend_is_model_unavailable(tmp_path, monkeypatch):
    lib, artifact, ctx, _ = make_artifact(tmp_path, textured_image())
    monkeypatch.setattr(text_removal, "text_boxes", lambda path: None)
    result = registry.execute("text_removal", ctx, artifact, {"mode": "auto"})
    assert result.status == "FAILED"
    assert result.error_code == "MODEL_UNAVAILABLE"
    assert "手动" in (result.message or "")


def test_region_mode_repairs_only_rectangle_and_rejects_bad_bounds(tmp_path, monkeypatch):
    image = textured_image()
    image = draw_box(image, 30, 40, 40, 24)
    lib, artifact, ctx, _ = make_artifact(tmp_path, image)

    def must_not_call(path):
        raise AssertionError("region 模式不应调用 OCR")

    monkeypatch.setattr(text_removal, "text_boxes", must_not_call)
    result = registry.execute("text_removal", ctx, artifact, {
        "mode": "region", "x": 30, "y": 40, "width": 40, "height": 24, "padding": 0})
    assert result.status == "SUCCEEDED", result.message
    out = Image.open(lib / result.artifact.relative_path)
    assert diff_count(image, out, (30, 40, 40, 24)) > 300
    assert diff_count(image, out, (0, 0, 25, 200)) == 0

    out_of_bounds = registry.execute("text_removal", ctx, artifact, {
        "mode": "region", "x": 150, "y": 10, "width": 40, "height": 20})
    assert out_of_bounds.status == "FAILED" and out_of_bounds.error_code == "INVALID_PARAMS"
    too_big = registry.execute("text_removal", ctx, artifact, {
        "mode": "region", "x": 0, "y": 0, "width": 140, "height": 150})
    assert too_big.status == "FAILED" and too_big.error_code == "INVALID_PARAMS"
    assert "60%" in (too_big.message or "")


def test_auto_rejects_when_matched_text_area_exceeds_60_percent(tmp_path, monkeypatch):
    image = textured_image()
    lib, artifact, ctx, _ = make_artifact(tmp_path, image)
    huge = [{"text": "大段文案", "confidence": 0.9, "x": 0, "y": 0, "width": 160, "height": 150}]
    monkeypatch.setattr(text_removal, "text_boxes", lambda path: huge)
    result = registry.execute("text_removal", ctx, artifact, {"mode": "auto", "padding": 0})
    assert result.status == "FAILED" and result.error_code == "INVALID_PARAMS"


def test_text_removal_preserves_alpha_and_is_cancellable(tmp_path):
    image = textured_image(mode="RGBA")
    image = draw_box(image, 20, 20, 30, 16)
    lib, artifact, ctx, _ = make_artifact(tmp_path, image)
    result = registry.execute("text_removal", ctx, artifact, {
        "mode": "region", "x": 20, "y": 20, "width": 30, "height": 16})
    assert result.status == "SUCCEEDED"
    out = Image.open(lib / result.artifact.relative_path)
    assert out.mode == "RGBA"
    assert np.array_equal(np.asarray(out.getchannel("A")), np.asarray(image.getchannel("A")))

    cancelled_ctx = ToolContext(root=lib, work_dir=ctx.work_dir, step_no=1, cancel=lambda: True)
    cancelled = registry.execute("text_removal", cancelled_ctx, artifact, {
        "mode": "region", "x": 20, "y": 20, "width": 30, "height": 16})
    assert cancelled.status == "FAILED" and cancelled.error_code == "CANCELLED"


def test_real_ocr_smoke_on_library_image_optional(tmp_path):
    """真实 Vision OCR 烟测：优先取第一张能识别出文字的本地素材，删除文字并断言发生变化。"""
    if not ocr.available():
        assert text_removal.text_boxes(ROOT / "missing.png") is None
        pytest.skip("当前系统未启用 Vision OCR")
    candidates = sorted((ROOT / "runtime/media-library/images").glob("*.jpg"))[:40]
    if not candidates:
        pytest.skip("本机没有真实素材图片")
    chosen = None
    for path in candidates:
        boxes = ocr.text_boxes(path)
        if boxes and any(b["confidence"] >= 0.3 for b in boxes):
            chosen = (path, boxes)
            break
    if chosen is None:
        pytest.skip("样本中未找到带文字的图片（不计为失败）")
    source_path, boxes = chosen
    with Image.open(source_path) as im:
        image = im.convert("RGB")
    lib, artifact, ctx, _ = make_artifact(tmp_path, image, name="real_text.png")
    result = registry.execute("text_removal", ctx, artifact, {"mode": "auto"})
    assert result.status == "SUCCEEDED", result.message
    assert result.metrics["boxes_removed"] >= 1
    out = Image.open(lib / result.artifact.relative_path)
    assert out.size == image.size
    first = sorted(boxes, key=lambda b: b["x"] + b["y"])[0]
    x = max(0, first["x"] - 8)
    y = max(0, first["y"] - 8)
    w = min(image.width - x, first["width"] + 16)
    h = min(image.height - y, first["height"] + 16)
    assert diff_count(image, out, (x, y, max(1, w), max(1, h))) > 0
