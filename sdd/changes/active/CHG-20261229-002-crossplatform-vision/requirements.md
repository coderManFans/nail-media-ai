# 需求 — CHG-20261229-002-crossplatform-vision

## 背景
Docker 验收（CHG-20261229-001）暴露两个问题：
1. Linux 容器无法调用 macOS Vision，导致 `ocr_text=false`、`face_detection=false`；人脸检测不可用被当作"未知"放行，可能绕过素材发布审核（不能把"无法检测"视为"没有人脸"）。
2. 容器内再起 Ollama 并拉取 `qwen2.5vl:7b` 成本高（6GB+）且在受限网络失败；宿主机已就绪的 Ollama 可直接复用。

## 目标（D07）
- **OCR Provider**：macOS 用 Apple Vision；Docker/Linux 用 RapidOCR（ONNX Runtime，PP-OCR 模型随包分发）；都不可用时 `backend=unavailable`，`text_source=unavailable` 且界面显示「本机未启用文字识别」，不假装"无可见文字"。
- **人脸检测 Provider**：macOS 用 Apple Vision；Docker/Linux 用 OpenCV YuNet（`models.vision.lock.json` 登记 sha256，缺失/不符按不可用处理，不自动下载）；都不可用时 `has_face_source=unavailable` + `face_verification_unavailable`，强制 `need_review=true`、`recommendation_eligible=false`（fail-closed），不静默当作无人脸。
- **统一结果格式**：OCR `{"text","lines","backend"}` + 像素框 `{"text","confidence","x","y","width","height"}`；人脸 `{"has_face","faces","backend"}`；下游打标、图片文字检索、水印/文字擦除、合格判定无需区分后端。
- **Provider 选择**：`NAIL_MEDIA_OCR_PROVIDER` / `NAIL_MEDIA_FACE_PROVIDER`（`auto|vision|rapidocr|opencv_yunet|unavailable`），默认 `auto`；`/api/ai/status` 增加 `providers` 字段，前端展示识别引擎。
- **真实图片对照验证**：同一批真实素材对比 macOS Vision 与容器 RapidOCR / YuNet，记录召回/误报/文本相似度；不能用 mock 或无检测结果代替。
- **复用宿主机 Ollama**：`docker compose --profile demo up -d --build` 不再启动容器内 Ollama，默认 `NAIL_MEDIA_OLLAMA_URL=http://host.docker.internal:11434` 并配置 `extra_hosts: host.docker.internal:host-gateway`，离线时仍明确标识「AI 离线演示」。

## 非目标
- 不改变打标/检索/审核/上传的业务口径（`has_face=true` 仍不合格；`has_face_source` 新增 `opencv_yunet` 值）。
- 不引入第二期智能编辑能力；不修改历史素材库数据（对照测试只读宿主素材库）。
- 不打包或上传任何用户图片到外部服务。

## 约束
- 先补红灯测试（`tests/test_vision_providers.py`）再实现；未实测项如实标注。
- 模型权重只从 `models.vision.lock.json` 读取 sha256，禁止运行时自动下载。
- Docker 构建上下文继续排除 `runtime/`、密钥与 Cookie；演示数据卷独立。
