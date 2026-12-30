"""DEPLOY-BR-001..006：Docker 演示部署（构建、数据卷初始化、AI 接入、运行隔离、一键演示、验收流程）。

全部用例离线执行：不依赖 Docker 守护进程、不访问网络、不调用真实 Ollama。
真实容器验收证据见 sdd/changes/active/CHG-20261229-001-docker-demo-deploy/evidence/。
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from nail_media.api import context as api_context
from nail_media.api.application import create_app
from nail_media.api.routers import ai_status
from nail_media.service.demo import seed as demo_seed
from test_nail_part_consistency import sample

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = {"Origin": "http://localhost:18080"}


# --------------------------------------------------------------------------- 工具

def make_image(path: Path, color=(210, 120, 150), size=(420, 520), *, seed=0, quality=88) -> Path:
    """生成低频块状纹理的 JPEG 小图：不同 seed 感知哈希不同，重编码后仍稳定（近似重复可判定）。"""
    import numpy as np

    rng = np.random.default_rng(seed)
    width, height = size
    blocks = 8
    grid = rng.uniform(0.55, 1.0, size=(blocks, blocks, 1)).astype("float32")
    xs = (np.arange(width) * blocks // width).clip(0, blocks - 1)
    ys = (np.arange(height) * blocks // height).clip(0, blocks - 1)
    field = grid[ys][:, xs, 0]
    base = np.array(color, dtype="float32")[None, None, :] * field[:, :, None]
    canvas = np.clip(base, 0, 255).astype("uint8")
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(canvas).save(path, "JPEG", quality=quality)
    return path


def finished_payload(**over):
    data = sample(nail_part="hand", description="手指展示完成的粉色法式美甲",
                  visual_evidence="两只手指展示粉色法式美甲，指尖白色边线",
                  colors=["粉色"], styles=["法式"], nail_shape="圆甲",
                  style_evidence={"法式": "指尖白色边线"}).result()
    data["content_type"] = "finished"
    data["design_visibility"] = "clear"
    for computed in ("need_review", "review_reasons", "recommendation_eligible"):
        data.pop(computed, None)
    data.update(over)
    return data


def fake_ocr(path):
    return {"text": "圣诞美甲 新款", "lines": [], "backend": "vision"}


def fake_face(path):
    return {"has_face": False, "faces": 0, "backend": "vision"}


def fake_verifier(path, model):
    return {"process": False, "reason": "成品展示", "objects": []}


def seed_root(tmp_path: Path, count: int = 2) -> Path:
    images = tmp_path / "seed-src"
    for index in range(count):
        make_image(images / f"seed-{index}.jpg", color=(60 + 70 * index, 110, 190), seed=index + 1)
    root = tmp_path / "media-library"
    report = demo_seed.seed_if_needed(root, images)
    assert report["seeded"] is True
    return root


# --------------------------------------------------------------------------- DEPLOY-BR-001 容器构建

def test_d01_backend_image_pins_dependencies_and_supports_arm64():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "python:3.12-slim-bookworm" in dockerfile
    assert "requirements.lock" in dockerfile and "requirements.vision.lock" in dockerfile
    assert "HEALTHCHECK" in dockerfile and "/api/health" in dockerfile
    assert "ENTRYPOINT" in dockerfile and "docker/entrypoint.sh" in dockerfile
    # 固定依赖：lock 文件必须存在且每行精确钉版本（允许 --hash 之外的注释/空行）
    lock = (ROOT / "requirements.lock").read_text(encoding="utf-8").splitlines()
    pins = [line.strip() for line in lock if line.strip() and not line.strip().startswith("#")]
    assert len(pins) >= 10
    assert all("==" in line for line in pins), [line for line in pins if "==" not in line][:5]
    assert not any(line.startswith("nail-media-ai") for line in pins)
    # 跨平台视觉依赖：RapidOCR 用 --no-deps 单独固定，避免拉取带 GUI 依赖的 opencv-python
    vision_lock = (ROOT / "requirements.vision.lock").read_text(encoding="utf-8").splitlines()
    vision_pins = [l.strip() for l in vision_lock if l.strip() and not l.strip().startswith("#")]
    assert vision_pins and all("==" in line for line in vision_pins)
    assert any(line.startswith("rapidocr-onnxruntime==") for line in vision_pins)
    assert "--no-deps" in dockerfile
    for dep in ("onnxruntime==", "pyclipper==", "Shapely==", "six==", "opencv-python-headless==",
                "icrawler==", "bs4=="):
        assert any(line.startswith(dep) for line in pins), dep


def test_d01_frontend_nginx_proxy_and_healthcheck():
    dockerfile = (ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    assert "node:22-alpine" in dockerfile and "nginx:1.27-alpine" in dockerfile
    assert "npm ci" in dockerfile and "npm run build" in dockerfile
    assert "HEALTHCHECK" in dockerfile
    nginx = (ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert "listen 18080;" in nginx
    assert "location /api/" in nginx and "proxy_pass http://api:8000;" in nginx
    assert "try_files $uri $uri/ /index.html;" in nginx
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    assert '"${NAIL_MEDIA_WEB_PORT:-18080}:18080"' in compose
    assert "NAIL_MEDIA_WEB_PORT" in (ROOT / "docs" / "DOCKER_DEMO.md").read_text(encoding="utf-8")
    assert "condition: service_healthy" in compose


def test_d01_origin_whitelist_covers_docker_demo_and_is_configurable(monkeypatch, tmp_path):
    assert "http://localhost:18080" in api_context.allowed_origins()
    assert "http://127.0.0.1:18080" in api_context.allowed_origins()
    monkeypatch.setenv("NAIL_MEDIA_ALLOWED_ORIGINS", "http://example.lan:18080, http://localhost:18080")
    assert "http://example.lan:18080" in api_context.allowed_origins()
    assert api_context.allowed_origins().count("http://localhost:18080") == 1

    root = seed_root(tmp_path)
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    monkeypatch.delenv("NAIL_MEDIA_DEMO_MODE", raising=False)
    client = TestClient(create_app(root))
    asset = client.get("/api/assets").json()["items"][0]
    body = finished_payload()
    assert client.put(f"/api/assets/{asset['image_sha']}/review", json=body,
                      headers={"Origin": "http://evil.example"}).status_code == 403
    ok = client.put(f"/api/assets/{asset['image_sha']}/review", json=body, headers=ORIGIN)
    assert ok.status_code == 200


# --------------------------------------------------------------------------- DEPLOY-BR-002 数据初始化

def test_d02_first_start_seeds_isolated_demo_volume(tmp_path):
    root = seed_root(tmp_path, count=2)
    assert (root / "demo-seed.json").is_file()
    report = json.loads((root / "demo-seed.json").read_text(encoding="utf-8"))
    assert report["seeded"] is True and report["import"]["imported"] == 2
    assert report["cluster"]["clusters"] == 2
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        assert db.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0] == 2
        assert db.execute("SELECT COUNT(*) FROM image_clusters").fetchone()[0] == 2
    # 样例图片落在数据卷 images 目录，payload 指向卷内路径
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        payload = json.loads(db.execute("SELECT payload FROM crawler_assets LIMIT 1").fetchone()[0])
    assert Path(payload["path"]).is_file() and str(root) in payload["path"]
    # 只写 --root，不碰其它目录
    assert not (tmp_path / "runtime").exists()


def test_d02_repeated_start_is_idempotent_and_keeps_data(tmp_path):
    root = seed_root(tmp_path, count=2)
    again = demo_seed.seed_if_needed(root, tmp_path / "seed-src")
    assert again["seeded"] is False and again["reason"] == "already_initialized"
    assert again["assets"] == 2


def test_d02_import_dedupes_exact_and_near_duplicates(tmp_path):
    root = seed_root(tmp_path, count=2)
    seed_files = sorted((tmp_path / "seed-src").glob("*.jpg"))
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    make_image(incoming / "new.jpg", color=(30, 200, 120), seed=9)
    (incoming / "exact-copy.jpg").write_bytes(seed_files[0].read_bytes())
    with Image.open(seed_files[0]) as image:
        image.save(incoming / "near-copy.jpg", "JPEG", quality=40)
    report = demo_seed.import_images(root, incoming)
    assert (report["total"], report["imported"], report["duplicates"], report["near_duplicates"], report["failed"]) == (3, 1, 1, 1, 0)
    results = {item["file"]: item["result"] for item in report["items"]}
    assert results == {"new.jpg": "imported", "exact-copy.jpg": "duplicate", "near-copy.jpg": "near_duplicate"}
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        assert db.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0] == 3


# --------------------------------------------------------------------------- DEPLOY-BR-003 AI 接入

def test_d03_ollama_url_is_unified_and_configurable(monkeypatch, tmp_path):
    from nail_media.tool.llm import ollama_client, ollama_config, recognition_client
    from nail_media.service import part_review

    monkeypatch.delenv("NAIL_MEDIA_OLLAMA_URL", raising=False)
    assert ollama_config.base_url() == "http://127.0.0.1:11434"
    monkeypatch.setenv("NAIL_MEDIA_OLLAMA_URL", "http://ollama:11434/")
    assert ollama_config.base_url() == "http://ollama:11434"
    assert ollama_config.chat_url() == "http://ollama:11434/api/chat"
    assert ollama_config.tags_url() == "http://ollama:11434/api/tags"
    assert ollama_client.chat_url is ollama_config.chat_url
    assert recognition_client.chat_url is ollama_config.chat_url
    assert part_review.chat_url is ollama_config.chat_url

    # 适配器实测走统一地址
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": json.dumps({"text": "猫眼教程", "lines": []})}}

    class FakeClient:
        def post(self, url, json=None):
            captured["url"] = url
            return FakeResponse()

    image = make_image(tmp_path / "probe.jpg")
    out = recognition_client.analyze(image, prompt="p", schema={"type": "object"}, client=FakeClient())
    assert captured["url"] == "http://ollama:11434/api/chat"
    assert out == {"text": "猫眼教程", "lines": []}


def test_d03_ai_status_online_and_offline_modes(monkeypatch, tmp_path):
    root = seed_root(tmp_path, count=2)
    monkeypatch.delenv("NAIL_MEDIA_DEMO_MODE", raising=False)
    calls = {}

    def ready_probe(url, timeout=1.0):
        calls["url"] = url
        return {"reachable": True, "models": ["qwen2.5vl:7b"], "error": ""}

    monkeypatch.setattr(ai_status, "probe_ollama", ready_probe)
    online = ai_status.build_status(root)
    assert calls["url"].endswith("/api/tags")
    assert online["mode"] == "online" and online["ollama"]["tagging_ready"] is True
    assert online["capabilities"]["ai_tagging"] is True
    assert online["demo"]["seeded"] is True and online["demo"]["assets"] == 2
    assert "AI 在线" in online["notice"]

    monkeypatch.setattr(ai_status, "probe_ollama",
                        lambda url, timeout=1.0: {"reachable": True, "models": ["qwen2.5:7b"], "error": ""})
    missing = ai_status.build_status(root)
    assert missing["mode"] == "offline_demo"
    assert missing["ollama"]["reachable"] is True and missing["ollama"]["tagging_ready"] is False
    assert "离线演示" in missing["notice"] and "qwen2.5vl:7b" in missing["notice"]

    monkeypatch.setattr(ai_status, "probe_ollama",
                        lambda url, timeout=1.0: {"reachable": False, "models": [], "error": "ConnectError"})
    client = TestClient(create_app(root))
    offline = client.get("/api/ai/status").json()
    assert offline["mode"] == "offline_demo" and offline["capabilities"]["ai_tagging"] is False
    assert "离线演示" in offline["notice"]


def test_d03_semantic_search_unavailable_returns_actionable_503(monkeypatch, tmp_path):
    root = seed_root(tmp_path, count=1)
    client = TestClient(create_app(root))

    class BrokenEncoder:
        def __init__(self, *args, **kwargs):
            raise ImportError("open_clip missing")

    monkeypatch.setattr(api_context, "Encoder", BrokenEncoder)
    response = client.get("/api/search", params={"q": "裸粉色猫眼"})
    assert response.status_code == 503
    detail = response.json()["detail"]
    assert "语义检索模型不可用" in detail and "颜色/款式/甲型/图片文字" in detail
    # 纯条件检索不依赖编码模型，仍可用
    assert client.get("/api/search", params={"color": "粉色"}).status_code == 200


# --------------------------------------------------------------------------- DEPLOY-BR-004 运行隔离

def test_d04_demo_mode_blocks_cloud_writes_but_allows_collection(monkeypatch, tmp_path):
    root = seed_root(tmp_path, count=1)
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    monkeypatch.setenv("NAIL_MEDIA_DEMO_MODE", "1")
    client = TestClient(create_app(root))

    # 云端上传/删除/永久删除与互动云同步仍被演示模式隔离
    blocked = [
        client.post("/api/cloud/upload", json={"dry_run": False, "confirm_authorized": True, "limit": 1}, headers=ORIGIN),
        client.post("/api/cloud/delete-assets", json={"shas": ["a" * 64], "dry_run": False, "confirm_authorized": True}, headers=ORIGIN),
        client.post("/api/cloud/permanent-delete", json={"shas": ["a" * 64], "dry_run": False, "confirm_authorized": True}, headers=ORIGIN),
        client.post("/api/interactions/sync", json={"dry_run": True}, headers=ORIGIN),
    ]
    for response in blocked:
        assert response.status_code == 403, response.text
        assert "演示模式" in response.json()["detail"]

    # 采集任务配置/执行/调度/登录不再被演示模式拦截（去掉「真实采集与生产流水线」限制）
    collection_router = (ROOT / "nail_media" / "api" / "routers" / "collection.py").read_text(encoding="utf-8")
    jobs_router = (ROOT / "nail_media" / "api" / "routers" / "jobs.py").read_text(encoding="utf-8")
    assert "block_in_demo" not in collection_router and "block_in_demo" not in jobs_router

    workdir = tmp_path / "cfg"
    (workdir / "config").mkdir(parents=True)
    (workdir / "config" / "collection.json").write_text(json.dumps({"tasks": [{
        "id": "t1", "name": "示例", "platform": "baidu", "keyword": "日式美甲",
        "limit": 3, "interval_hours": 24, "enabled": True,
    }]}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.chdir(workdir)
    saved = client.put("/api/collection", json=[{
        "id": "t1", "keyword": "日式美甲教程", "limit": 5, "interval_hours": 12, "enabled": False,
    }], headers=ORIGIN)
    assert saved.status_code == 200, saved.text
    assert saved.json()[0]["keyword"] == "日式美甲教程"
    # 只读接口仍可用
    assert client.get("/api/cloud/status").status_code == 200
    assert client.get("/api/statistics").status_code == 200
    assert client.get("/api/ai/status").status_code == 200


def test_d04_dockerignore_and_compose_keep_secrets_and_runtime_out():
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for pattern in ("runtime", ".venv", ".env", "*cookie*", "*tiktok-session*", "*.pem", "*.key", "*.sqlite3", "frontend/node_modules"):
        assert pattern in ignore, pattern
    frontend_ignore = (ROOT / "frontend" / ".dockerignore").read_text(encoding="utf-8")
    assert "node_modules" in frontend_ignore and ".env" in frontend_ignore
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    for forbidden in ("COS_SECRET", "COS_SECRET_KEY", "COOKIE", "NAIL_MEDIA_PLATFORM_ACCOUNT"):
        assert forbidden not in compose
    assert "NAIL_MEDIA_DEMO_MODE" in compose and "NAIL_MEDIA_DISABLE_SCHEDULER" in compose


# --------------------------------------------------------------------------- DEPLOY-BR-005 一键演示

def test_d05_compose_demo_profile_is_one_command_stack():
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    for service in ("api:", "web:"):
        assert service in compose
    assert compose.count('profiles: ["demo"]') >= 2
    assert "demo-media:/app/runtime/media-library" in compose
    assert "./runtime" not in compose, "演示数据卷不能挂载宿主 runtime 目录"
    # 复用宿主机 Ollama（不再在容器里重复拉模型），Linux 宿主也能解析 host.docker.internal
    assert "NAIL_MEDIA_OLLAMA_URL: ${NAIL_MEDIA_OLLAMA_URL:-http://host.docker.internal:11434}" in compose
    assert "host.docker.internal:host-gateway" in compose
    assert "ollama/ollama" not in compose and "ollama-data" not in compose
    docs = (ROOT / "docs" / "DOCKER_DEMO.md").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for text in (docs, readme):
        assert "docker compose --profile demo up -d --build" in text
        assert "http://localhost:18080" in text
    entry = (ROOT / "docker" / "entrypoint.sh").read_text(encoding="utf-8")
    assert "nail_media.service.demo.seed" in entry and "NAIL_MEDIA_DEMO_SEED" in entry


# --------------------------------------------------------------------------- DEPLOY-BR-006 验收流程

def test_d06_full_demo_acceptance_flow(tmp_path, monkeypatch):
    """全新库 → 首次导入 → AI 打标（假模型）→ 人工审核 → 检索 → 再导入去重 → 重启数据保留。"""
    from nail_media.service.tagging.tag_pipeline import run as tag_run

    root = seed_root(tmp_path, count=2)
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    monkeypatch.delenv("NAIL_MEDIA_DEMO_MODE", raising=False)

    # AI 标签（注入确定性分析器，替代真实 Ollama；真实模型在容器验收里跑）
    report = tag_run(root, limit=10, analyzer=lambda p, m: finished_payload(),
                     ocr_recognizer=fake_ocr, face_detector=fake_face, process_verifier=fake_verifier)
    assert report["processed"] == 2 and report["success"] == 2 and report["failed"] == 0

    client = TestClient(create_app(root))
    stats = client.get("/api/statistics").json()
    assert stats["crawler_assets"] == 2 and stats["image_tags"] == 2

    assets = client.get("/api/assets", params={"state": "success"}).json()
    assert assets["total"] == 2
    sha = assets["items"][0]["image_sha"]
    assert client.get(f"/api/images/{sha}").status_code == 200

    # 标签检索 + 图片文字检索（AI 检索）
    by_color = client.get("/api/search", params={"color": "粉色", "style": "法式"}).json()
    assert [item["image_sha"] for item in by_color] and by_color[0]["image_sha"]
    by_text = client.get("/api/search", params={"text": "圣诞"}).json()
    assert len(by_text) == 2

    # 人工审核（写入人工标签，素材列表变为 manual）
    reviewed = client.put(f"/api/assets/{sha}/review", json=finished_payload(colors=["酒红色"]), headers=ORIGIN)
    assert reviewed.status_code == 200 and reviewed.json()["colors"] == ["酒红色"]
    assert any(item["image_sha"] == sha and item["status"] == "manual"
               for item in client.get("/api/assets", params={"state": "manual"}).json()["items"])
    assert client.get("/api/search", params={"color": "酒红色"}).json()[0]["image_sha"] == sha

    # 图片导入 + 去重（新增 1、精确重复 1、近似重复 1）
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    make_image(incoming / "new.jpg", color=(20, 190, 120), seed=11)
    existing_file = root / "images" / Path(json.loads(
        sqlite3.connect(root / "catalog.sqlite3").execute(
            "SELECT payload FROM crawler_assets LIMIT 1").fetchone()[0])["path"]).name
    (incoming / "dup.jpg").write_bytes(existing_file.read_bytes())
    with Image.open(existing_file) as image:
        image.save(incoming / "near.jpg", "JPEG", quality=40)
    imported = demo_seed.import_images(root, incoming)
    assert (imported["imported"], imported["duplicates"], imported["near_duplicates"]) == (1, 1, 1)
    assert client.get("/api/assets", params={"state": "pending"}).json()["total"] == 1

    # 关闭重启：同一数据卷重新建 app，数据与人工审核都在
    restarted = TestClient(create_app(root))
    assert restarted.get("/api/statistics").json()["image_tags"] == 2
    assert restarted.get("/api/assets", params={"state": "manual"}).json()["total"] == 1
    assert restarted.get("/api/ai/status").status_code == 200


def test_d06_frontend_surfaces_ai_mode_and_capabilities():
    app = (ROOT / "frontend" / "src" / "App.vue").read_text(encoding="utf-8")
    dashboard = (ROOT / "frontend" / "src" / "views" / "Dashboard.vue").read_text(encoding="utf-8")
    status = (ROOT / "frontend" / "src" / "composables" / "useAiStatus.ts").read_text(encoding="utf-8")
    assert "/api/ai/status" in status
    assert "AI 在线" in app and "AI 离线演示" in app and "aiStatus.notice" in app
    assert "AI 能力状态" in dashboard and "语义检索" in dashboard and "演示数据" in dashboard


def test_d08_demo_container_is_also_editing_acceptance_env():
    """演示容器同时当验收/测试环境：素材加工可一键开关，迁移/worker/模型地址都跟着就绪。"""
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    assert "NAIL_MEDIA_EDITING_ENABLED: ${NAIL_MEDIA_EDITING_ENABLED:-0}" in compose
    assert "NAIL_MEDIA_EDITING_OLLAMA_URL: ${NAIL_MEDIA_EDITING_OLLAMA_URL:-http://host.docker.internal:11434}" in compose
    assert "NAIL_MEDIA_EDITING_MODEL_ALLOWED_HOSTS: ${NAIL_MEDIA_EDITING_MODEL_ALLOWED_HOSTS:-host.docker.internal}" in compose

    entry = (ROOT / "docker" / "entrypoint.sh").read_text(encoding="utf-8")
    assert "nail_media.repository.editing_migration" in entry and "--phase2" in entry
    assert "nail_media.task.editing_worker" in entry and "NAIL_MEDIA_EDITING_WORKER" in entry

    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY nail-media-skills ./nail-media-skills" in dockerfile
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert "nail-media-skills" not in ignore
    # 全部代码：前端构建上下文包含独立「云端对账」与「素材加工」页面
    assert (ROOT / "frontend" / "src" / "views" / "CloudInventory.vue").is_file()
    assert (ROOT / "frontend" / "src" / "views" / "Editing.vue").is_file()
