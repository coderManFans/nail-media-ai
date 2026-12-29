# 方案 — CHG-20261229-002-crossplatform-vision

## 影响分析
- 新增：`nail_media/tool/vision/ocr.py`（Provider 化重写）、`nail_media/tool/vision/face.py`（Provider 化重写）、
  `models/vision/face_detection_yunet_2023mar.onnx`、`models.vision.lock.json`、`requirements.vision.lock`、
  `scripts/vision_cross_platform_compare.py`、`tests/test_vision_providers.py`、本变更集。
- 修改：`nail_media/service/tagging/tag_pipeline.py`（人脸不可用 fail-closed；OCR `text_source` 允许 `rapidocr`）、
  `nail_media/service/tagging/ocr_backfill.py`（跳过任意有效后端）、`nail_media/service/search/visual_search.py`
  （文字检索接受 `rapidocr`）、`nail_media/api/routers/ai_status.py`（`providers` 字段）、
  `frontend/src/composables/useAiStatus.ts`、`frontend/src/views/Dashboard.vue`（展示识别引擎中文名）、
  `Dockerfile`（`COPY models` + `models.vision.lock.json` + `requirements.vision.lock --no-deps`）、
  `requirements.lock`（补 onnxruntime/pyclipper/Shapely/six 固定版本）、`compose.yaml`（移除容器内 ollama/ollama-pull，默认复用宿主机 Ollama）、
  `pyproject.toml`（`vision-linux` extra）、`docs/DOCKER_DEMO.md`、`README.md`、
  `tests/test_tag_text.py`、`tests/test_content_type_review.py`、`tests/test_docker_demo.py`、
  `scripts/docker_demo_acceptance.py`（D07 Provider 检查）、ai-tagging / deployment 规格与索引。
- 数据库：无表结构变更；`image_tags.payload.text_source` 新增 `rapidocr`，`has_face_source` 新增 `opencv_yunet` / `unavailable`。
- 回滚：Provider 选择设为 `unavailable`（或还原提交）即回到旧行为；不涉及数据迁移。

## 技术方案
### OCR Provider（`nail_media/tool/vision/ocr.py`）
- `provider()`：`NAIL_MEDIA_OCR_PROVIDER` 显式指定或 auto（darwin 优先 Vision，其次 RapidOCR；其它平台 RapidOCR；都不可用 `unavailable`）。
- Apple Vision：`VNRecognizeTextRequest` 结果转统一像素框（左上原点）；RapidOCR：`RapidOCR()` 引擎懒加载缓存 + 锁，
  `[[四点框, text, score]]` → 统一像素框，`score < 0.30` 过滤；引擎加载失败→不可用；单图异常→空文本但不伪装不可用。
- `recognize` 去重行后输出 `{"text","lines","backend"}`；`text_boxes` 不可用返回 `None`（水印/文字擦除据此报 `MODEL_UNAVAILABLE`）。
### 人脸 Provider（`nail_media/tool/vision/face.py`）
- `provider()`：`NAIL_MEDIA_FACE_PROVIDER` 或 auto（darwin Vision 优先，其它 OpenCV YuNet）。
- YuNet：权重路径 `NAIL_MEDIA_FACE_MODEL_PATH` 或 `models/vision/face_detection_yunet_2023mar.onnx`；加载前按
  `models.vision.lock.json` 校验 sha256；读图失败/推理异常/权重缺失→`unavailable`（不当作无人脸）。
- 预处理：长边 > 640 缩放到 640（YuNet 训练人脸范围 10–300px）；阈值 0.75（真实素材标定：真实人脸全命中、无脸样本 0 误报）。
### 链路 fail-closed
- `tag_pipeline`：人脸后端 `unavailable` 或异常 → `has_face_source=unavailable`、追加复核原因 `face_verification_unavailable`、
  `need_review=true`、`recommendation_eligible=false`，保留模型 `has_face` 不冒充已验证。
- OCR：`text_source` 允许 `vision|rapidocr|tesseract`；`ocr_backfill` 跳过已识别素材；`visual_search.text_matches` 同步接受 `rapidocr`。
### Docker / 宿主机 Ollama
- `requirements.vision.lock`：`rapidocr-onnxruntime==1.4.4`，`pip install --no-deps`（依赖已在 `requirements.lock` 固定，避免拉取带 GUI 的 `opencv-python` 覆盖 `opencv-python-headless`）。
- `compose.yaml`：移除 `ollama`/`ollama-pull` 服务与 `ollama-data` 卷；`NAIL_MEDIA_OLLAMA_URL` 默认 `http://host.docker.internal:11434`；
  添加 `extra_hosts: host.docker.internal:host-gateway`；`NAIL_MEDIA_OCR_PROVIDER`/`NAIL_MEDIA_FACE_PROVIDER` 默认 `auto`。
- `GET /api/ai/status` 增加 `providers: {"ocr","face"}`；Dashboard 展示「可用（RapidOCR）/（OpenCV YuNet）/（Apple Vision）」。

## UI 验收清单
- UI-001/003/010：能力状态仍用中文结构化展示，识别引擎仅以中文/专有名词短标注（Apple Vision / RapidOCR / OpenCV YuNet），不展示 JSON 或技术参数。
- 离线与不可用状态继续用中文提示（「AI 离线演示」「不可用」）。

## 风险
- YuNet 阈值基于本机 550 张素材标定，极端角度/遮挡人脸可能漏检；漏检代价是人工复核而非自动放行（OCR/人脸可用性已由 Provider 保障）。
- RapidOCR 依赖 onnxruntime，镜像体积增加约 60MB；`--no-deps` 需保证 `requirements.lock` 已固定其依赖（有测试断言）。
- 宿主机 Ollama 需监听在容器可达地址（Docker Desktop 默认可达 `host.docker.internal`；Linux 需 `OLLAMA_HOST=0.0.0.0`）。
- 未实测 amd64 运行时（本机 arm64）；Linux 无 Apple Vision 的对照只验证了容器侧两种 Provider。
