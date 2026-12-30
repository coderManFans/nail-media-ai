# syntax=docker/dockerfile:1
# 后端镜像（D01）：多架构基础镜像（amd64/arm64），依赖版本由 requirements.lock 固定。
FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    NAIL_MEDIA_ROOT=/app/runtime/media-library \
    NAIL_MEDIA_DISABLE_SCHEDULER=1 \
    HF_HOME=/app/.cache/huggingface \
    # OpenCV 推理日志静默；视觉 Provider 通过 models/vision 与 RapidOCR 工作
    OPENCV_LOG_LEVEL=SILENT

WORKDIR /app

# ffmpeg/libgomp1：媒体与 torch 运行时依赖；curl：容器 healthcheck
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libgomp1 curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.lock requirements.vision.lock ./
# torch/torchvision 锁为 +cpu 轮子（无 CUDA 依赖，容器内只跑 CPU 推理）
RUN pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.lock \
    && pip install --no-cache-dir --no-deps -r requirements.vision.lock

COPY pyproject.toml models.lock.json models.vision.lock.json ./
COPY nail_media ./nail_media
COPY scripts ./scripts
COPY config ./config
COPY models ./models
COPY demo ./demo
# 加工/识别 Skill 静态资源（只读 prompts/schemas/references，无密钥）：容器内规划与复核依赖
COPY nail-media-skills ./nail-media-skills
COPY docker/entrypoint.sh /usr/local/bin/nail-entrypoint
RUN chmod +x /usr/local/bin/nail-entrypoint

# 预下载语义检索视觉编码权重，容器离线也能做语义/以图搜图；离线构建失败不阻塞启动
RUN python -c "import open_clip; open_clip.create_model_and_transforms('ViT-B-32', pretrained='laion2b_s34b_b79k', device='cpu'); print('clip weights prefetched')" \
    || echo "CLIP 权重预下载失败（离线构建），语义检索将在有网络时按需下载" >&2

# 演示数据目录：实际数据落在 docker 命名卷 /app/runtime/media-library
RUN mkdir -p /app/runtime/media-library

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --start-period=25s --retries=5 \
    CMD curl -fsS http://127.0.0.1:8000/api/health || exit 1

ENTRYPOINT ["nail-entrypoint"]
CMD ["uvicorn", "nail_media.api:app", "--host", "0.0.0.0", "--port", "8000"]
