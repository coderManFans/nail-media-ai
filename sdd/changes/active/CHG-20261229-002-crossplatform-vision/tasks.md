# Tasks — CHG-20261229-002-crossplatform-vision

- [x] T01 注册新规则 TAG-BR-010 / DEPLOY-BR-007，同步修订 TAG-BR-003/006、DEPLOY-BR-003/005 规格表述与索引
- [x] T02 红灯测试 `tests/test_vision_providers.py`（Provider 选择、统一格式、不可用语义、YuNet 缩放/阈值、fail-closed、锁校验）
- [x] T03 OCR Provider：Apple Vision + RapidOCR + unavailable，统一像素框结构
- [x] T04 人脸 Provider：Apple Vision + OpenCV YuNet（sha256 锁校验、640 缩放、0.75 阈值）+ unavailable
- [x] T05 链路兼容：`text_source=rapidocr` 可检索/不回填；人脸不可用 fail-closed 人工复核；`/api/ai/status` providers + 前端展示
- [x] T06 Docker：`requirements.vision.lock`、`models/vision` 与锁文件入镜像；compose 移除容器 Ollama、默认复用宿主 Ollama
- [x] T07 文档与验收脚本：`docs/DOCKER_DEMO.md`、`README.md`、`scripts/vision_cross_platform_compare.py`、D07 检查
- [x] T08 Docker 真实对照：真实素材 macOS Vision vs 容器 RapidOCR/YuNet，记录证据；全量回归 + 前端构建/测试 + SDD/UI 校验
