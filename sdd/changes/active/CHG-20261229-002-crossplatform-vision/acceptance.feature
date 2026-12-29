# language: zh-CN
功能: 跨平台视觉 Provider 与复用宿主机 Ollama（D07）

  @TAG-BR-010
  场景: OCR 按环境选择 Provider 并保持统一格式
    假如 macOS 上 Apple Vision 可用则使用 vision，Linux 容器使用 rapidocr
    当 对图片执行 OCR
    那么 返回 {"text","lines","backend"} 与像素框 {"text","confidence","x","y","width","height"}
    并且 全部不可用时 backend=unavailable，text_source=unavailable，不冒充「无可见文字」
    并且 rapidocr 识别的文字可用于图片文字检索，且不被 ocr_backfill 覆盖

  @TAG-BR-010
  场景: 人脸检测不可用时 fail-closed
    假如 人脸检测 Provider 不可用或推理异常
    当 打标流程处理图片
    那么 has_face_source=unavailable 且追加 face_verification_unavailable
    并且 need_review=true、recommendation_eligible=false，不当作「无人脸」放行

  @TAG-BR-010
  场景: 跨平台人脸检测在真实素材上有效
    假如 Linux 容器使用 OpenCV YuNet（长边缩放到 640，阈值 0.75）
    当 对真实素材运行人脸检测
    那么 真实人脸被检出，无脸样本不产生误报
    并且 权重仅从 models.vision.lock.json 校验 sha256，缺失时不自动下载

  @DEPLOY-BR-007
  场景: 演示栈复用宿主机 Ollama 并内置跨平台视觉依赖
    当 执行 docker compose --profile demo up -d --build
    那么 compose 不再启动容器内 Ollama，api 默认访问 http://host.docker.internal:11434
    并且 镜像内置 RapidOCR 与 YuNet 权重，/api/ai/status 返回 providers
    并且 宿主机 Ollama 离线时仍标识「AI 离线演示」并可浏览演示数据
