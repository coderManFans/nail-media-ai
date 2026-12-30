# Docker 演示部署与验收入口（D01–D07）

变更集：`sdd/changes/active/CHG-20261229-001-docker-demo-deploy`、`sdd/changes/active/CHG-20261229-002-crossplatform-vision`。
验收统一在 Docker 环境执行，默认不触碰本机 `runtime/media-library`、不开启 COS 云端写入。

## 一键启动（D05）

```bash
docker compose --profile demo up -d --build
```

- 本地访问：<http://localhost:18080>（默认端口 18080，避开常见的 8080 冲突）
- 换端口：`NAIL_MEDIA_WEB_PORT=18090 docker compose --profile demo up -d`（Origin 白名单与验收脚本 `--base` 同步）
- 停止：`docker compose --profile demo down`（保留数据卷）
- 重置演示数据：`docker compose --profile demo down -v`（删除 `demo-media` 卷）
- 查看状态/日志：`docker compose --profile demo ps`、`docker compose --profile demo logs -f api`

## 服务与端口（D01）

| 服务 | 端口 | 说明 |
|---|---|---|
| `web` | `18080`（宿主） | Nginx 提供前端构建产物并反向代理 `/api/` 到 `api:8000`，带 `/healthz` 健康检查 |
| `api` | 仅容器内 `8000` | FastAPI 后端，镜像内置 `HEALTHCHECK`（`GET /api/health`） |

- 模型推理**复用宿主机 Ollama**（`host.docker.internal:11434`，compose 已配置 `extra_hosts: host.docker.internal:host-gateway`），容器内不再重复拉取模型；宿主机先执行 `ollama pull qwen2.5vl:7b` 并保持 `ollama serve` 运行。离线或宿主机无 Ollama 时接口返回 `offline_demo`，页面明确标识「AI 离线演示」，演示数据仍可浏览。

- 后端镜像 `python:3.12-slim-bookworm`、前端 `node:22-alpine` + `nginx:1.27-alpine`，均为多架构基础镜像（amd64/arm64）。
- 依赖由 `requirements.lock` 精确固定；跨平台视觉依赖（RapidOCR）由 `requirements.vision.lock` 固定并用 `--no-deps` 安装，避免拉取带 GUI 依赖的 `opencv-python` 覆盖 headless 版本；构建时预下载语义检索 CLIP 权重，容器离线也能做语义/以图搜图（预下载失败不阻塞启动）。
- 人脸检测权重 `models/vision/face_detection_yunet_2023mar.onnx`（YuNet，MIT，232KB）随仓库/镜像分发，`models.vision.lock.json` 登记 sha256，运行时只读校验且不自动下载。
- 写操作白名单：`ALLOWED_ORIGINS` 默认包含 `http://localhost:18080`、`http://127.0.0.1:18080`，可用 `NAIL_MEDIA_ALLOWED_ORIGINS`（逗号分隔）追加其它来源。

## 数据初始化与导入（D02）

- 独立命名卷 `demo-media` 挂载到 `/app/runtime/media-library`，不读写宿主 `runtime/media-library`。
- 首次启动（卷为空）入口脚本自动执行 `python -m nail_media.service.demo.seed`：导入 `demo/seed/images` 6 张样例图片 → 聚类 → 写入 `demo-seed.json`。
- 重启复用同一卷，检测到已有数据即跳过初始化，数据不丢。
- 导入新图片并去重（示例目录含 1 新增 + 1 精确重复 + 1 近似重复）：

```bash
docker compose --profile demo exec api python -m nail_media.service.demo.seed \
  --root /app/runtime/media-library --import-dir /app/demo/seed/import-sample
```

导入自己的图片：

```bash
docker compose --profile demo cp ./my-images/. api:/tmp/import
docker compose --profile demo exec api python -m nail_media.service.demo.seed \
  --root /app/runtime/media-library --import-dir /tmp/import
```

去重规则：sha256 完全一致 → `duplicate`；感知哈希相近（阈值同采集链路 `similar`）→ `near_duplicate`；均不落库、不复制文件。

## AI 接入（D03）

- 统一模型地址：`NAIL_MEDIA_OLLAMA_URL`（默认 `http://127.0.0.1:11434`，compose 内默认 `http://host.docker.internal:11434` 复用宿主机 Ollama）。
- 能力检测接口：`GET /api/ai/status`
  - `mode`: `online`（Ollama 可达且打标模型就绪）/ `offline_demo`
  - `ollama`: 地址、是否可达、可用模型列表、打标模型与是否就绪
  - `capabilities`: AI 打标、语义检索、图片文字识别、人脸检测、素材加工开关
  - `providers`: 当前 OCR / 人脸检测后端（`vision`（Apple Vision）/ `rapidocr` / `opencv_yunet` / `unavailable`）
  - `demo`: 演示模式、是否已初始化、素材/标签/向量数量
- Ollama 就绪：在「任务管理」或素材管理页启动「补打标签」（`POST /api/jobs` `kind=tags`）即可真实推理。
- 离线时：页面顶部显示「AI 离线演示」标签与提示，仍可浏览演示数据、已生成标签与人工审核；语义检索不可用时 `GET /api/search?q=...` 返回 503 中文建议（改用颜色/款式/甲型/图片文字筛选）。
- 覆盖模型地址（如连接其他机器上的 Ollama）：

```bash
NAIL_MEDIA_OLLAMA_URL=http://192.168.1.10:11434 docker compose --profile demo up -d
```

## 跨平台视觉 Provider（D07）

| 能力 | macOS 原生 | Docker / Linux | 不可用时 |
|---|---|---|---|
| AI 标签 | 宿主机 Ollama | 宿主机 Ollama（`host.docker.internal`） | 标记「AI 离线演示」 |
| 图片文字识别 | Apple Vision | RapidOCR（ONNX Runtime，模型随包） | `text_source=unavailable`，界面显示「本机未启用文字识别」 |
| 人脸检测 | Apple Vision | OpenCV YuNet（`models.vision.lock.json` 校验 sha256） | `has_face_source=unavailable` 且 `face_verification_unavailable` 进入人工复核，不冒充「无人脸」 |

- Provider 选择：`NAIL_MEDIA_OCR_PROVIDER`、`NAIL_MEDIA_FACE_PROVIDER`，取值 `auto|vision|rapidocr|opencv_yunet|unavailable`，默认 `auto`（darwin 优先 Vision，Linux 用 RapidOCR / OpenCV YuNet）。
- YuNet 参数：长边缩到 640px 再推理（人脸落在训练范围 10–300px），置信度阈值 0.75（真实素材标定：真实人脸全命中、无脸样本 0 误报，见验收证据）。
- 统一结果格式：OCR `{"text","lines","backend"}` + 像素框 `{"text","confidence","x","y","width","height"}`；人脸 `{"has_face","faces","backend"}`。下游打标、图片文字检索、水印/文字擦除与合格判定无需区分后端。
- 真实图片对照测试（同一张图对比 macOS Vision 与容器 RapidOCR/YuNet）通过宿主机 `scripts/vision_cross_platform_compare.py` 执行，结果记录在证据目录；`unavailable` 不允许视为「无人脸/无文字」。

## 运行隔离（D04）

- `NAIL_MEDIA_DEMO_MODE=1` 时禁用：COS 上传/删除/永久删除、云端互动数据同步（返回 403 中文原因）。
- 真实采集任务与生产流水线、采集任务配置修改、采集调度、平台扫码登录在演示模式下可用（镜像已内置 `icrawler` 等采集依赖，仅依赖演示数据卷，不注入云端凭证）。
- 交互定时同步由 `NAIL_MEDIA_DISABLE_SCHEDULER=1` 关闭；素材加工开关 `NAIL_MEDIA_EDITING_ENABLED` 默认 `0`（关闭，前端不显示「素材加工」菜单）：
  演示环境同时充当验收/测试环境，验收素材加工链路时用 `NAIL_MEDIA_EDITING_ENABLED=1 docker compose --profile demo up -d` 打开，菜单即出现且 `/api/editing/*` 不再返回 503。
- 素材加工的自然语言计划模型（EDIT2-BR-001）：非容器默认只允许 loopback（`NAIL_MEDIA_EDITING_OLLAMA_URL` 缺省 `http://127.0.0.1:11434`）；容器里 `compose.yaml` 已默认指向 `http://host.docker.internal:11434` 并把 `host.docker.internal` 加入 `NAIL_MEDIA_EDITING_MODEL_ALLOWED_HOSTS` 白名单，两边都能直接用宿主机 Ollama。仍拒绝凭据、路径、查询串与非白名单主机。
- 开关打开时容器入口自动做两件事：① 补建编辑域表（`editing_migration` 001/002，幂等、先备份）；② 启动 `nail_media.task.editing_worker --once` 看护循环（单机单 worker，持生产锁；`NAIL_MEDIA_EDITING_WORKER=0` 可关）。不开 worker 时计划/任务会一直停在待处理。
- 非容器本地验收不需要容器：本机 Ollama 默认 `127.0.0.1:11434` 即 loopback，无需配白名单；`.venv/bin/python -m nail_media.task.editing_worker --root runtime/media-library --loop` 与容器同一逻辑（空闲即退出，需要时重跑）。
- 写保护保持开启（`NAIL_MEDIA_ENABLE_WRITES=1` + Origin 白名单），仅允许本地人工审核/标签编辑。
- 镜像不打包 Cookie、账号、COS 密钥：`.dockerignore` 排除 `runtime/`、`logs/`、`.env*`、`*cookie*`、`*tiktok-session*`、密钥证书与归档；compose 不注入任何云端凭证。

## 验收入口（D06）

```bash
# 1. 全新环境首次启动
docker compose --profile demo down -v
docker compose --profile demo up -d --build
curl -s http://localhost:18080/api/health            # {"ready": true}
curl -s http://localhost:18080/api/ai/status         # mode/notice/capabilities/demo
curl -s http://localhost:18080/api/statistics        # crawler_assets=6, image_clusters=6

# 2. 关闭重启数据不丢
docker compose --profile demo restart
curl -s http://localhost:18080/api/statistics

# 3. 图片导入与去重（1 新增 / 1 精确重复 / 1 近似重复）
docker compose --profile demo exec api python -m nail_media.service.demo.seed \
  --root /app/runtime/media-library --import-dir /app/demo/seed/import-sample

# 4. AI 打标（Ollama 就绪时真实推理）
curl -s -X POST http://localhost:18080/api/jobs \
  -H 'Content-Type: application/json' -H 'Origin: http://localhost:18080' \
  -d '{"kind":"tags","limit":20}'
curl -s http://localhost:18080/api/jobs

# 5. 人工审核（写保护 + Origin 白名单）
curl -s -X PUT http://localhost:18080/api/assets/<sha>/review \
  -H 'Content-Type: application/json' -H 'Origin: http://localhost:18080' \
  -d '{"is_nail_art":true,"image_quality":"high","colors":["粉色"],"styles":["法式"],"nail_shape":"圆甲","nail_length":"短甲","decorations":[],"finish":[],"scenes":[],"seasons":[],"visual_evidence":"两只手指展示粉色法式美甲","inference_evidence":"","description":"手指展示完成的粉色法式美甲","confidence":0.9,"inference_confidence":0,"content_type":"finished","nail_part":"hand","design_visibility":"clear","style_evidence":{"法式":"指尖白色边线"}}'

# 6. 检索
curl -s 'http://localhost:18080/api/search?color=粉色&style=法式'
curl -s 'http://localhost:18080/api/search?text=圣诞'

# 7. 素材加工（第 2 期智能编辑）验收：需先打开开关
NAIL_MEDIA_EDITING_ENABLED=1 docker compose --profile demo up -d
curl -s http://localhost:18080/api/editing/capabilities   # enabled=true, tools[].available
curl -s http://localhost:18080/api/editing/recipes        # 默认关闭时为 503 FEATURE_DISABLED
```

浏览器侧访问 <http://localhost:18080>：数据总览（含 AI 能力状态与识别引擎）、素材管理（列表/详情/人工审核/标签筛选）、智能检索（语义/文字/条件）、任务管理（补打标签）；开启加工开关后侧边栏多出「素材加工」（智能方案/处理方案/提交任务/版本审核/发布）。验收记录见 `sdd/changes/active/CHG-20261229-001-docker-demo-deploy/evidence/`。
