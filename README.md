# Nail Media AI

Phase 1: multi-platform nail art catalog collection, deduplication and authorized media storage. Phase 2: Ollama vision tagging.

## Docker 一键演示（推荐验收方式）

```bash
docker compose --profile demo up -d --build
```

启动后访问 <http://localhost:18080>（默认端口 18080，避开常见的 8080 冲突；可用 `NAIL_MEDIA_WEB_PORT` 覆盖）。
演示数据卷独立、默认关闭真实采集与 COS；AI 推理复用宿主机 Ollama（`host.docker.internal:11434`，需宿主机已 `ollama pull qwen2.5vl:7b`），离线时明确标识；Linux 容器内 OCR 用 RapidOCR、人脸检测用 OpenCV YuNet（跨平台 Provider，与 macOS Vision 统一输出）。
详细说明（服务/数据卷/AI 接入/运行隔离/验收命令）见 [docs/DOCKER_DEMO.md](docs/DOCKER_DEMO.md)。

## 本地开发

```bash
python -m uvicorn nail_media.api:app --host 127.0.0.1 --port 8000
cd frontend && npm run dev
```
