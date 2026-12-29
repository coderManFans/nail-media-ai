"""跨平台视觉 Provider（TAG-BR-008 / DEPLOY-BR-007）：OCR 与人脸检测按环境切换，统一结果格式。

覆盖：Provider 选择与覆盖、不可用语义（不当作"无文字/无人脸"）、RapidOCR/OpenCV YuNet
统一输出结构、权重 sha256 校验、打标链路 fail-closed 与 text_source=rapidocr 兼容。
"""
import hashlib
import json
import sqlite3
import types
from pathlib import Path

import pytest
from PIL import Image

from nail_media.tool.vision import face, ocr

ROOT = Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------- OCR Provider

class FakeEngine:
    def __init__(self, result=None, boom=False):
        self.result = result
        self.boom = boom
        self.paths = []

    def __call__(self, path, *args, **kwargs):
        self.paths.append(path)
        if self.boom:
            raise RuntimeError("engine failure")
        return self.result, [0.01]


def _fake_ocr_result():
    return [
        [[[10, 20], [110, 20], [110, 50], [10, 50]], " 新年美甲 ", 0.95],
        [[[200, 400], [300, 400], [300, 430], [200, 430]], "低置信噪点", 0.10],
        [[[5, 60], [105, 60], [105, 90], [5, 90]], "新年美甲", 0.90],
    ]


def test_ocr_provider_selection_follows_env_and_availability(monkeypatch):
    monkeypatch.setattr(ocr, "_modules", lambda: None)
    monkeypatch.delenv("NAIL_MEDIA_OCR_PROVIDER", raising=False)
    monkeypatch.setattr(ocr, "_rapidocr_engine", lambda: FakeEngine())

    # auto：无 Apple Vision 时落到 RapidOCR
    assert ocr.provider() == "rapidocr" and ocr.available() is True

    # 显式要求 vision 但系统框架不可用 → unavailable（不偷偷换实现）
    monkeypatch.setenv("NAIL_MEDIA_OCR_PROVIDER", "vision")
    assert ocr.provider() == "unavailable" and ocr.available() is False

    # 显式 rapidocr 且引擎缺失 → unavailable
    monkeypatch.setenv("NAIL_MEDIA_OCR_PROVIDER", "rapidocr")
    monkeypatch.setattr(ocr, "_rapidocr_engine", lambda: None)
    assert ocr.provider() == "unavailable"

    # 显式关闭
    monkeypatch.setattr(ocr, "_rapidocr_engine", lambda: FakeEngine())
    monkeypatch.setenv("NAIL_MEDIA_OCR_PROVIDER", "unavailable")
    assert ocr.provider() == "unavailable"
    assert ocr.recognize("/tmp/x.jpg") == {"text": "", "lines": [], "backend": "unavailable"}
    assert ocr.text_boxes("/tmp/x.jpg") is None


def test_rapidocr_returns_unified_lines_text_and_boxes(monkeypatch):
    monkeypatch.setattr(ocr, "_modules", lambda: None)
    monkeypatch.setenv("NAIL_MEDIA_OCR_PROVIDER", "rapidocr")
    engine = FakeEngine(_fake_ocr_result())
    monkeypatch.setattr(ocr, "_rapidocr_engine", lambda: engine)

    outcome = ocr.recognize("/tmp/a.jpg")
    assert outcome["backend"] == "rapidocr"
    assert outcome["lines"] == ["新年美甲"]              # 去重 + 去空白 + 过滤低置信
    assert outcome["text"] == "新年美甲"
    assert engine.paths == ["/tmp/a.jpg"]

    boxes = ocr.text_boxes("/tmp/a.jpg")
    # 低置信行被过滤；同一文本的不同行都保留在像素框里（去重在 recognize 的 lines/text）
    assert len(boxes) == 2
    assert boxes[0] == {"text": "新年美甲", "confidence": 0.95, "x": 10, "y": 20,
                        "width": 100, "height": 30}
    # 与 Apple Vision 像素框 schema 完全一致，下游水印/文字擦除无需区分后端
    assert set(boxes[0]) == {"text", "confidence", "x", "y", "width", "height"}


def test_rapidocr_engine_load_failure_degrades_to_unavailable(monkeypatch):
    broken = types.ModuleType("rapidocr_onnxruntime")

    class Broken:
        def __init__(self):
            raise RuntimeError("models missing")

    broken.RapidOCR = Broken
    monkeypatch.setitem(__import__("sys").modules, "rapidocr_onnxruntime", broken)
    monkeypatch.setattr(ocr, "_ENGINE", None)
    monkeypatch.setattr(ocr, "_ENGINE_FAILED", False)
    monkeypatch.setattr(ocr, "_modules", lambda: None)
    monkeypatch.setenv("NAIL_MEDIA_OCR_PROVIDER", "rapidocr")
    try:
        assert ocr.provider() == "unavailable"
        assert ocr._ENGINE_FAILED is True
    finally:
        ocr._ENGINE = None
        ocr._ENGINE_FAILED = False


def test_rapidocr_engine_exception_on_single_image_does_not_break_tagging(monkeypatch):
    monkeypatch.setattr(ocr, "_modules", lambda: None)
    monkeypatch.setenv("NAIL_MEDIA_OCR_PROVIDER", "rapidocr")
    monkeypatch.setattr(ocr, "_rapidocr_engine", lambda: FakeEngine(boom=True))
    assert ocr.recognize("/tmp/broken.jpg") == {"text": "", "lines": [],
                                               "backend": "rapidocr"}


# --------------------------------------------------------------------------- Face Provider

class FakeCv2:
    INTER_AREA = 3

    def __init__(self, faces, image=True, shape=(480, 640, 3)):
        self.faces = faces
        self.image = image
        self.shape = shape
        self.created = []
        self.resized = []

    def imread(self, path):
        return types.SimpleNamespace(shape=self.shape) if self.image else None

    def resize(self, image, size, interpolation=None):
        self.resized.append(size)
        return types.SimpleNamespace(shape=(size[1], size[0], 3))

    def FaceDetectorYN_create(self, model, config, size, score_threshold, nms, top_k):
        fake = self

        class Detector:
            def __init__(self):
                fake.created.append({"model": model, "size": size,
                                     "score_threshold": score_threshold})

            def detect(self, image):
                if fake.faces is None:
                    return 0, None
                return len(fake.faces), fake.faces

        return Detector()


def _use_yunet(monkeypatch, fake_cv2):
    monkeypatch.setitem(__import__("sys").modules, "cv2", fake_cv2)
    monkeypatch.setattr(face, "_cv2_available", lambda: True)
    monkeypatch.setenv("NAIL_MEDIA_FACE_PROVIDER", "opencv_yunet")
    monkeypatch.delenv("NAIL_MEDIA_FACE_MODEL_PATH", raising=False)


def test_face_provider_selection_and_unavailable_semantics(monkeypatch, tmp_path):
    monkeypatch.setattr(face, "_modules", lambda: None)
    monkeypatch.setattr(face, "_yunet_available", lambda: True)
    monkeypatch.delenv("NAIL_MEDIA_FACE_PROVIDER", raising=False)
    assert face.provider() == "opencv_yunet" and face.available() is True

    monkeypatch.setenv("NAIL_MEDIA_FACE_PROVIDER", "vision")
    assert face.provider() == "unavailable"
    assert face.detect("/tmp/x.jpg") == {"has_face": False, "faces": 0,
                                        "backend": "unavailable"}

    # 权重缺失/校验不符 → 不自动下载，按不可用处理
    monkeypatch.setenv("NAIL_MEDIA_FACE_PROVIDER", "opencv_yunet")
    bad = tmp_path / "bad.onnx"
    bad.write_bytes(b"not the model")
    monkeypatch.setenv("NAIL_MEDIA_FACE_MODEL_PATH", str(bad))
    assert face._yunet_model() is None


def test_yunet_detect_filters_low_scores_and_uses_unified_schema(monkeypatch):
    fake_cv2 = FakeCv2(faces=[[1, 2, 3, 4, 0.9], [5, 6, 7, 8, 0.2]])
    _use_yunet(monkeypatch, fake_cv2)
    outcome = face.detect("/tmp/photo.jpg")
    assert outcome == {"has_face": True, "faces": 1, "backend": "opencv_yunet"}
    assert fake_cv2.created and fake_cv2.created[0]["score_threshold"] == face.YUNET_MIN_CONFIDENCE
    assert Path(fake_cv2.created[0]["model"]).name == face.YUNET_FILENAME
    assert fake_cv2.resized == []                      # 已 <= 640 不缩放


def test_yunet_downscales_large_images_before_detect(monkeypatch):
    fake_cv2 = FakeCv2(faces=[[1, 2, 3, 4, 0.9]], shape=(1920, 1080, 3))
    _use_yunet(monkeypatch, fake_cv2)
    outcome = face.detect("/tmp/photo.jpg")
    assert outcome == {"has_face": True, "faces": 1, "backend": "opencv_yunet"}
    assert fake_cv2.resized == [(360, 640)]
    assert fake_cv2.created[0]["size"] == (360, 640)


def test_yunet_no_face_and_unreadable_image_are_distinguished(monkeypatch):
    _use_yunet(monkeypatch, FakeCv2(faces=None))
    assert face.detect("/tmp/photo.jpg") == {"has_face": False, "faces": 0,
                                            "backend": "opencv_yunet"}

    # 图片读不出来属于检测失败，不能当作"没有人脸"
    _use_yunet(monkeypatch, FakeCv2(faces=None, image=False))
    assert face.detect("/tmp/missing.jpg") == {"has_face": False, "faces": 0,
                                              "backend": "unavailable"}


def test_yunet_model_matches_vision_lock_and_file_sha256():
    lock = json.loads((ROOT / "models.vision.lock.json").read_text(encoding="utf-8"))
    entry = next(m for m in lock["models"] if m["id"] == face.YUNET_ID)
    model_file = ROOT / "models" / "vision" / face.YUNET_FILENAME
    assert model_file.is_file()
    digest = hashlib.sha256(model_file.read_bytes()).hexdigest()
    assert digest == entry["sha256"] == face.lock_entry()["sha256"]
    assert entry["license"] == "MIT" and entry["verified"] is True
    assert model_file.stat().st_size == entry["bytes"] == 232589


def test_real_opencv_yunet_runs_on_blank_image_when_installed(monkeypatch):
    pytest.importorskip("cv2")
    image = ROOT / "models" / "vision" / face.YUNET_FILENAME
    if not image.is_file():
        pytest.skip("YuNet 权重缺失")
    tmp = ROOT / "runtime" / "pytest-yunet-blank.png"
    tmp.parent.mkdir(exist_ok=True)
    try:
        Image.new("RGB", (160, 160), "white").save(tmp)
        monkeypatch.setenv("NAIL_MEDIA_FACE_PROVIDER", "opencv_yunet")
        monkeypatch.delenv("NAIL_MEDIA_FACE_MODEL_PATH", raising=False)
        outcome = face.detect(tmp)
        assert outcome["backend"] == "opencv_yunet" and outcome["has_face"] is False
    finally:
        tmp.unlink(missing_ok=True)


# --------------------------------------------------------------------------- 打标链路与检索兼容

def _tag_payload(**overrides):
    base = dict(is_nail_art=True, image_quality="high", colors=["粉色"], styles=[],
                decorations=[], finish=["亮面"], scenes=[], seasons=[], nail_shape="方圆甲",
                nail_length="中长甲", visual_evidence="v", inference_evidence="",
                inference_confidence=0.9, description="d", confidence=0.9,
                content_type="finished", nail_part="hand", design_visibility="clear",
                text="")
    return {**base, **overrides}


def _seed_catalog(root):
    (root / "images").mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (120, 120), "pink").save(root / "images" / "a.jpg")
    from nail_media.model.video_assets import sha256_file
    sha = sha256_file(root / "images" / "a.jpg")
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
        db.execute("INSERT INTO crawler_assets VALUES (?,?,?)",
                   (sha, "0", json.dumps({"path": str(root / "images" / "a.jpg")})))
    return sha


def _saved_payload(root):
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        row = db.execute("SELECT status, payload FROM image_tags").fetchone()
    return row[0], json.loads(row[1])


def test_face_unavailable_fails_closed_to_manual_review(tmp_path):
    from nail_media.service.tagging import tag_pipeline
    _seed_catalog(tmp_path)
    report = tag_pipeline.run(
        tmp_path, limit=1, analyzer=lambda p, m: _tag_payload(),
        ocr_recognizer=lambda p: {"text": "", "lines": [], "backend": "unavailable"},
        face_detector=lambda p: {"has_face": False, "faces": 0, "backend": "unavailable"})
    assert report["processed"] == 1
    status, payload = _saved_payload(tmp_path)
    assert status == "review"
    assert payload["has_face"] is False and payload["has_face_source"] == "unavailable"
    assert payload["need_review"] is True and payload["recommendation_eligible"] is False
    assert "face_verification_unavailable" in payload["review_reasons"]


def test_face_detector_exception_also_fails_closed(tmp_path):
    from nail_media.service.tagging import tag_pipeline
    _seed_catalog(tmp_path)

    def boom(path):
        raise RuntimeError("detector crashed")

    report = tag_pipeline.run(
        tmp_path, limit=1, analyzer=lambda p, m: _tag_payload(),
        ocr_recognizer=lambda p: {"text": "", "lines": [], "backend": "unavailable"},
        face_detector=boom)
    assert report["face_errors"]
    status, payload = _saved_payload(tmp_path)
    assert status == "review" and payload["has_face_source"] == "unavailable"
    assert payload["recommendation_eligible"] is False


def test_rapidocr_text_source_is_stored_and_searchable(tmp_path):
    from nail_media.service.search.visual_search import text_matches
    from nail_media.service.tagging import ocr_backfill, tag_pipeline
    _seed_catalog(tmp_path)
    report = tag_pipeline.run(
        tmp_path, limit=1, analyzer=lambda p, m: _tag_payload(),
        ocr_recognizer=lambda p: {"text": "新年美甲 #圣诞", "lines": ["新年美甲 #圣诞"],
                                  "backend": "rapidocr"},
        face_detector=lambda p: {"has_face": False, "faces": 0, "backend": "opencv_yunet"})
    assert report["processed"] == 1
    _status, payload = _saved_payload(tmp_path)
    assert payload["text"] == "新年美甲 #圣诞" and payload["text_source"] == "rapidocr"
    assert payload["has_face_source"] == "opencv_yunet"
    assert text_matches(payload, ["圣诞"])
    assert not text_matches({**payload, "text_source": "unavailable"}, ["圣诞"])
    assert ocr_backfill.pending(tmp_path) == 0      # RapidOCR 结果不会被回填覆盖


def test_ai_status_exposes_vision_providers(monkeypatch, tmp_path):
    from nail_media.api.routers import ai_status
    monkeypatch.setattr(ai_status, "probe_ollama",
                        lambda url, timeout=1.0: {"reachable": False, "models": [], "error": ""})
    monkeypatch.setenv("NAIL_MEDIA_OCR_PROVIDER", "unavailable")
    monkeypatch.setenv("NAIL_MEDIA_FACE_PROVIDER", "unavailable")
    status = ai_status.build_status(tmp_path)
    assert status["providers"] == {"ocr": "unavailable", "face": "unavailable"}
    assert status["capabilities"]["ocr_text"] is False
    assert status["capabilities"]["face_detection"] is False


def test_docker_image_and_compose_wire_linux_vision_providers():
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "NAIL_MEDIA_OCR_PROVIDER" in compose and "NAIL_MEDIA_FACE_PROVIDER" in compose
    assert "COPY models ./models" in dockerfile
    assert "requirements.vision.lock" in dockerfile
    assert (ROOT / "models" / "vision" / face.YUNET_FILENAME).is_file()
    docs = (ROOT / "docs" / "DOCKER_DEMO.md").read_text(encoding="utf-8")
    assert "RapidOCR" in docs and "YuNet" in docs and "host.docker.internal" in docs
