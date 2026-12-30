"""EDIT1-BR-010 / EDIT1-BR-011：去水印（watermark_removal）与背景虚化（background_blur）。

全部用 tmp_path + 合成图片 + 注入的假 OCR/假蒙版；真实 Vision 适配器用例在系统不支持时 skip。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from nail_media.model import editing_schema as schema
from nail_media.service.editing import tool_registry as registry
from nail_media.tool.media.editing import background_blur, watermark
from nail_media.tool.media.editing.common import ToolContext
from nail_media.tool.vision import foreground, ocr

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "sdd/changes/active/CHG-20261223-001-media-editing/contracts"


# ---------------------------------------------------------------------------
# 夹具
# ---------------------------------------------------------------------------

def textured_image(width=160, height=200, mode="RGB", seed=5) -> Image.Image:
    """高频纹理图：模糊/修复会显著改变像素，便于断言差异。"""
    rng = np.random.default_rng(seed)
    noise = rng.integers(0, 255, size=(height, width, 3), dtype=np.uint8)
    yy = np.linspace(0, 120, height, dtype=np.float32)[:, None, None]
    arr = np.clip(noise.astype(np.float32) * 0.6 + yy, 0, 255).astype(np.uint8)
    image = Image.fromarray(arr, "RGB")
    if mode == "RGBA":
        alpha = np.full((height, width), 200, dtype=np.uint8)
        alpha[:10, :] = 255
        arr4 = np.dstack([np.asarray(image), alpha])
        image = Image.fromarray(arr4, "RGBA")
    return image


def make_artifact(tmp_path: Path, image: Image.Image, name="input.png"):
    lib = tmp_path / "media-library"
    (lib / "images").mkdir(parents=True, exist_ok=True)
    rel = f"images/{name}"
    path = lib / rel
    image.save(path, format="PNG")
    data = path.read_bytes()
    artifact = schema.ImageArtifact(
        relative_path=rel, sha256=hashlib.sha256(data).hexdigest(),
        width=image.width, height=image.height, mime="image/png")
    ctx = ToolContext(root=lib, work_dir=lib / "derivatives" / ("a" * 64) / "run1", step_no=1)
    return lib, artifact, ctx, path


def draw_box(image: Image.Image, x: int, y: int, w: int, h: int, color=(10, 10, 10)) -> Image.Image:
    from PIL import ImageDraw

    copy = image.copy()
    ImageDraw.Draw(copy).rectangle([x, y, x + w - 1, y + h - 1], fill=color)
    return copy


def pixel_diff(a: Image.Image, b: Image.Image, box: tuple[int, int, int, int] | None = None) -> int:
    arr_a = np.asarray(a.convert("RGB"), dtype="int16")
    arr_b = np.asarray(b.convert("RGB"), dtype="int16")
    diff = np.abs(arr_a - arr_b).max(axis=2)
    if box is not None:
        x, y, w, h = box
        diff = diff[y:y + h, x:x + w]
    region = diff > 0
    return int(region.sum())


def load_output(lib: Path, artifact: schema.ImageArtifact) -> Image.Image:
    return Image.open(lib / artifact.relative_path)


# ---------------------------------------------------------------------------
# 注册表 / 契约
# ---------------------------------------------------------------------------

def test_new_tools_registered_with_contract_and_schema():
    ids = [spec.id for spec in registry.specs()]
    assert ids == ["quality_inspect", "crop", "resize", "sharpen", "denoise",
                   "super_resolution", "watermark_removal", "text_removal",
                   "smart_crop", "background_blur", "background_remove", "display_export"]
    caps = {item["id"]: item for item in registry.capabilities()}
    assert {"watermark_removal", "background_blur"} <= set(caps)
    assert caps["watermark_removal"]["resource_class"] == "cpu"
    assert caps["background_blur"]["resource_class"] == "ai"
    contract = json.loads((CONTRACTS / "recipe.schema.json").read_text(encoding="utf-8"))
    contract.pop("$schema", None)
    assert registry.recipe_schema() == contract
    assert len(schema.ERROR_CODES) == 9


def test_recipe_validation_accepts_both_new_tools_and_limits_duplicates():
    recipe = {
        "recipe_version": "1.0",
        "steps": [
            {"tool": "quality_inspect", "params": {}},
            {"tool": "watermark_removal", "params": {"mode": "auto"}},
            {"tool": "background_blur", "params": {"strength": 12, "feather": 4}},
            {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 1024}},
        ],
    }
    assert registry.validate_recipe(recipe)["steps"][1]["tool"] == "watermark_removal"

    duplicate_blur = {"recipe_version": "1.0", "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "background_blur", "params": {"strength": 12}},
        {"tool": "background_blur", "params": {"strength": 8}},
        {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 1024}},
    ]}
    with pytest.raises(schema.RecipeError, match="background_blur"):
        registry.validate_recipe(duplicate_blur)

    duplicate_wm = {"recipe_version": "1.0", "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "watermark_removal", "params": {"mode": "auto"}},
        {"tool": "watermark_removal", "params": {"mode": "region", "x": 1, "y": 1,
                                                 "width": 20, "height": 20}},
        {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 1024}},
    ]}
    with pytest.raises(schema.RecipeError, match="watermark_removal"):
        registry.validate_recipe(duplicate_wm)

    bad_param = {"recipe_version": "1.0", "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "background_blur", "params": {"strength": 99}},
        {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 1024}},
    ]}
    with pytest.raises(schema.RecipeError):
        registry.validate_recipe(bad_param)


# ---------------------------------------------------------------------------
# 去水印 watermark_removal
# ---------------------------------------------------------------------------

def test_watermark_params_validation(tmp_path):
    lib, artifact, ctx, _ = make_artifact(tmp_path, textured_image(100, 100))
    for params in [
        {"mode": "magic"},
        {"mode": "auto", "padding": 65},
        {"mode": "auto", "radius": 0},
        {"mode": "region"},
        {"mode": "region", "x": -1, "y": 0, "width": 20, "height": 20},
        {"mode": "region", "x": 0, "y": 0, "width": 0, "height": 20},
        {"mode": "auto", "unknown": 1},
    ]:
        result = registry.execute("watermark_removal", ctx, artifact, params)
        assert result.status == "FAILED" and result.error_code == "INVALID_PARAMS", params


def test_watermark_auto_removes_keyword_and_edge_text_but_keeps_body_text(tmp_path, monkeypatch):
    image = textured_image()
    image = draw_box(image, 100, 170, 50, 12)      # 右下角账号文字（边缘短文本）
    image = draw_box(image, 10, 8, 70, 12)         # 左上角「小红书号：123」（关键词）
    image = draw_box(image, 50, 80, 60, 14)        # 画面中央「法式渐变」：不应被删
    lib, artifact, ctx, _ = make_artifact(tmp_path, image)
    boxes = [
        {"text": "小红书号：12345", "confidence": 0.9, "x": 10, "y": 8, "width": 70, "height": 12},
        {"text": "@nails_by_lin", "confidence": 0.8, "x": 100, "y": 170, "width": 50, "height": 12},
        {"text": "法式渐变", "confidence": 0.9, "x": 50, "y": 80, "width": 60, "height": 14},
    ]
    monkeypatch.setattr(watermark, "text_boxes", lambda path: boxes)
    result = registry.execute("watermark_removal", ctx, artifact, {"mode": "auto", "padding": 4, "radius": 3})
    assert result.status == "SUCCEEDED", result.message
    assert result.metrics["boxes_removed"] == 2
    assert result.metrics["mode"] == "auto"
    out = load_output(lib, result.artifact)
    assert out.size == image.size
    # 水印盒（含 padding 4）内部被改动
    assert pixel_diff(image, out, (6, 4, 78, 20)) > 200
    assert pixel_diff(image, out, (96, 166, 58, 20)) > 100
    # 中央正文框完全保持不变
    assert pixel_diff(image, out, (50, 80, 60, 14)) == 0
    # 远离水印的区域也保持原样
    assert pixel_diff(image, out, (0, 120, 40, 30)) == 0


def test_watermark_auto_skips_when_no_watermark_text(tmp_path, monkeypatch):
    image = textured_image()
    lib, artifact, ctx, _ = make_artifact(tmp_path, image)
    for boxes in (
        [],
        [{"text": "法式渐变", "confidence": 0.9, "x": 40, "y": 80, "width": 60, "height": 14}],
        # 底部居中的教程字幕：虽然在底边，但不在左右角落，不应当作水印删除
        [{"text": "先涂底色再照灯", "confidence": 0.9, "x": 35, "y": 180, "width": 90, "height": 12}],
        # 角落里的中文普通文字（非平台关键词、不像账号名）也不自动删
        [{"text": "先涂底色再照灯", "confidence": 0.9, "x": 4, "y": 180, "width": 70, "height": 12}],
    ):
        monkeypatch.setattr(watermark, "text_boxes", lambda path, b=boxes: b)
        result = registry.execute("watermark_removal", ctx, artifact, {"mode": "auto"})
        assert result.status == "SKIPPED"
        assert result.artifact == artifact               # 输出不变，不伪造新文件
        assert result.metrics["boxes_removed"] == 0
        assert "水印" in result.metrics["reason"]


def test_watermark_auto_without_ocr_backend_is_model_unavailable(tmp_path, monkeypatch):
    image = textured_image()
    lib, artifact, ctx, _ = make_artifact(tmp_path, image)
    monkeypatch.setattr(watermark, "text_boxes", lambda path: None)
    result = registry.execute("watermark_removal", ctx, artifact, {"mode": "auto"})
    assert result.status == "FAILED"
    assert result.error_code == "MODEL_UNAVAILABLE"
    assert "手动" in (result.message or "")


def test_watermark_region_repairs_only_given_rectangle(tmp_path, monkeypatch):
    image = textured_image()
    image = draw_box(image, 30, 40, 40, 24)
    lib, artifact, ctx, _ = make_artifact(tmp_path, image)

    def must_not_call(path):
        raise AssertionError("region 模式不应调用 OCR")

    monkeypatch.setattr(watermark, "text_boxes", must_not_call)
    result = registry.execute("watermark_removal", ctx, artifact, {
        "mode": "region", "x": 30, "y": 40, "width": 40, "height": 24,
        "padding": 0, "radius": 4})
    assert result.status == "SUCCEEDED", result.message
    assert result.metrics["mode"] == "region"
    out = load_output(lib, result.artifact)
    assert pixel_diff(image, out, (30, 40, 40, 24)) > 300
    assert pixel_diff(image, out, (0, 0, 25, 200)) == 0
    assert pixel_diff(image, out, (80, 0, 80, 200)) == 0


def test_watermark_region_bounds_and_area_guard(tmp_path):
    image = textured_image(160, 200)
    lib, artifact, ctx, _ = make_artifact(tmp_path, image)
    out_of_bounds = registry.execute("watermark_removal", ctx, artifact, {
        "mode": "region", "x": 150, "y": 10, "width": 40, "height": 20})
    assert out_of_bounds.status == "FAILED"
    assert out_of_bounds.error_code == "INVALID_PARAMS"
    too_big = registry.execute("watermark_removal", ctx, artifact, {
        "mode": "region", "x": 0, "y": 0, "width": 140, "height": 150})
    assert too_big.status == "FAILED"
    assert too_big.error_code == "INVALID_PARAMS"
    assert "60%" in (too_big.message or "")
    # 贴边 + padding 自动裁剪，不报错
    edge = registry.execute("watermark_removal", ctx, artifact, {
        "mode": "region", "x": 0, "y": 0, "width": 20, "height": 20, "padding": 30})
    assert edge.status == "SUCCEEDED"


def test_watermark_preserves_alpha_and_is_cancellable(tmp_path, monkeypatch):
    image = textured_image(mode="RGBA")
    image = draw_box(image, 20, 20, 30, 16, color=(10, 10, 10))
    lib, artifact, ctx, _ = make_artifact(tmp_path, image)
    result = registry.execute("watermark_removal", ctx, artifact, {
        "mode": "region", "x": 20, "y": 20, "width": 30, "height": 16})
    assert result.status == "SUCCEEDED"
    out = load_output(lib, result.artifact)
    assert out.mode == "RGBA"
    assert np.array_equal(np.asarray(out.getchannel("A")), np.asarray(image.getchannel("A")))

    cancelled_ctx = ToolContext(root=lib, work_dir=ctx.work_dir, step_no=1,
                                cancel=lambda: True)
    cancelled = registry.execute("watermark_removal", cancelled_ctx, artifact, {
        "mode": "region", "x": 20, "y": 20, "width": 30, "height": 16})
    assert cancelled.status == "FAILED" and cancelled.error_code == "CANCELLED"


def test_ocr_text_boxes_api_contract_optional_smoke(tmp_path):
    """真实 OCR 适配器：可用时返回框坐标均在图片内；不可用返回 None。"""
    if not ocr.available():
        assert ocr.text_boxes(ROOT / "does-not-exist.png") is None
        pytest.skip("当前系统未启用 Vision OCR")
    image = Image.new("RGB", (400, 200), "white")
    from PIL import ImageDraw, ImageFont

    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.load_default(size=48)
    except TypeError:                                   # pragma: no cover - 旧 Pillow
        font = ImageFont.load_default()
    draw.text((30, 40), "XIAOHONGSHU ID 12345", fill="black", font=font)
    path = tmp_path / "text.png"
    image.save(path)
    boxes = ocr.text_boxes(path)
    assert boxes is not None and isinstance(boxes, list)
    for box in boxes:
        assert 0 <= box["x"] <= 400 and 0 <= box["y"] <= 200
        assert box["width"] >= 0 and box["height"] >= 0
        assert isinstance(box["text"], str) and box["text"].strip()


# ---------------------------------------------------------------------------
# 背景虚化 background_blur
# ---------------------------------------------------------------------------

def disc_mask(width: int, height: int, radius: int = 30) -> np.ndarray:
    yy, xx = np.mgrid[0:height, 0:width]
    cy, cx = height / 2, width / 2
    mask = (((xx - cx) ** 2 + (yy - cy) ** 2) <= radius ** 2).astype(np.float32)
    return mask


def test_background_blur_params_and_unavailable(monkeypatch):
    ctx = ToolContext(root=Path("."), work_dir=Path("."))
    artifact = schema.ImageArtifact("images/x.png", "a" * 64, 100, 100, "image/png")
    for params in [{"strength": 0}, {"strength": 31}, {"strength": 12, "feather": -1},
                   {"strength": 12, "feather": 21}, {"strength": 12, "extra": 1}]:
        result = registry.execute("background_blur", ctx, artifact, params)
        assert result.status == "FAILED" and result.error_code == "INVALID_PARAMS", params
    monkeypatch.setattr(background_blur.foreground, "available",
                        lambda: (False, "仅支持 macOS 14+ 的 Vision 前景遮罩"))
    result = registry.execute("background_blur", ctx, artifact, {"strength": 12})
    assert result.status == "FAILED"
    assert result.error_code == "MODEL_UNAVAILABLE"
    assert "macOS" in (result.message or "")


def test_background_blur_keeps_subject_and_blurs_background(tmp_path, monkeypatch):
    image = textured_image(120, 120)
    lib, artifact, ctx, _ = make_artifact(tmp_path, image)
    monkeypatch.setattr(background_blur.foreground, "subject_mask",
                        lambda path: disc_mask(120, 120, 30))
    result = registry.execute("background_blur", ctx, artifact, {"strength": 15, "feather": 0})
    assert result.status == "SUCCEEDED", result.message
    out = load_output(lib, result.artifact)
    assert out.size == image.size
    assert 0.1 < result.metrics["foreground_ratio"] < 0.35
    # 主体中心保持清晰（与输入逐像素一致）
    assert pixel_diff(image, out, (40, 40, 40, 40)) == 0
    # 背景角落被模糊（明显改动且高频方差下降）
    assert pixel_diff(image, out, (0, 0, 20, 20)) > 100
    before = np.asarray(image.convert("L"), dtype="float32")[0:20, 0:20]
    after = np.asarray(out.convert("L"), dtype="float32")[0:20, 0:20]
    assert after.std() < before.std() * 0.7


def test_background_blur_feather_softens_edge_transition(tmp_path, monkeypatch):
    image = textured_image(120, 120)
    lib, artifact, ctx, _ = make_artifact(tmp_path, image)
    monkeypatch.setattr(background_blur.foreground, "subject_mask",
                        lambda path: disc_mask(120, 120, 30))
    hard = registry.execute("background_blur", ctx, artifact, {"strength": 15, "feather": 0})
    soft = registry.execute("background_blur", ctx, artifact, {"strength": 15, "feather": 8})
    assert hard.status == soft.status == "SUCCEEDED"
    hard_img, soft_img = load_output(lib, hard.artifact), load_output(lib, soft.artifact)
    # 主体中心依然不变（羽化只影响边缘过渡带）；边缘带在羽化后有差异且不是全清晰
    assert pixel_diff(image, soft_img, (55, 55, 10, 10)) == 0
    assert pixel_diff(hard_img, soft_img, (20, 55, 15, 10)) > 0
    assert pixel_diff(image, soft_img, (20, 55, 15, 10)) > 0


def test_background_blur_no_subject_or_full_cover_is_skipped(tmp_path, monkeypatch):
    image = textured_image(120, 120)
    lib, artifact, ctx, _ = make_artifact(tmp_path, image)
    cases = [None, np.zeros((120, 120), dtype=np.float32),
             np.ones((120, 120), dtype=np.float32)]
    for mask in cases:
        monkeypatch.setattr(background_blur.foreground, "subject_mask", lambda path, m=mask: m)
        result = registry.execute("background_blur", ctx, artifact, {"strength": 12})
        assert result.status == "SKIPPED"
        assert result.artifact == artifact
        assert result.metrics["reason"]


def test_background_blur_resizes_mismatched_mask_and_keeps_alpha(tmp_path, monkeypatch):
    image = textured_image(120, 120, mode="RGBA")
    lib, artifact, ctx, _ = make_artifact(tmp_path, image)
    small = disc_mask(60, 60, 15)
    monkeypatch.setattr(background_blur.foreground, "subject_mask", lambda path: small)
    result = registry.execute("background_blur", ctx, artifact, {"strength": 12, "feather": 2})
    assert result.status == "SUCCEEDED", result.message
    out = load_output(lib, result.artifact)
    assert out.size == (120, 120) and out.mode == "RGBA"
    assert np.array_equal(np.asarray(out.getchannel("A")), np.asarray(image.getchannel("A")))


def test_foreground_available_contract_and_optional_real_smoke(tmp_path):
    ok, reason = foreground.available()
    assert isinstance(ok, bool)
    if not ok:
        assert isinstance(reason, str) and reason
        assert foreground.subject_mask(ROOT / "missing.jpg") is None
        pytest.skip("当前系统不支持 Vision 前景遮罩")
    assert reason is None
    candidates = sorted((ROOT / "runtime/media-library/images").glob("*.jpg"))[:5]
    if not candidates:
        pytest.skip("本机没有真实素材图片")
    image_path = candidates[0]
    mask = foreground.subject_mask(image_path)
    assert mask is not None
    with Image.open(image_path) as im:
        assert mask.shape == (im.height, im.width)
    assert mask.dtype == np.float32
    assert float(mask.min()) >= 0.0 and float(mask.max()) <= 1.0
    assert 0.0 < float((mask > 0.5).mean()) < 1.0
