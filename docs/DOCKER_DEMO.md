# Docker 演示部署与验收入口（D01–D06）

变更集：`sdd/changes/active/CHG-20261229-001-docker-demo-deploy`。
验收统一在 Docker 环境执行，默认不触碰本机 `runtime/media-library`、不开启真实采集与 COS。

## 一键启动（D05）

```bash
docker compose --profile demo up -d --build
```

- 本地访问：<http://localhost:18080>（默认端口 18080，避开常见的 8080 冲突）
- 换端口：`NAIL_MEDIA_WEB_PORT=18090 docker compose --profile demo up -d`（Origin 白名单与验收脚本 `--base` 同步）
- 停止：`docker compose --profile demo down`（保留数据卷）
- 重置演示数据：`docker compose --profile demo down -v`（删除 `demo-media` / `ollama-data` 卷）
- 查看状态/日志：`docker compose --profile demo ps`、`docker compose --profile demo logs -f api`

## 服务与端口（D01）

| 服务 | 端口 | 说明 |
|---|---|---|
| `web` | `18080`（宿主） | Nginx 提供前端构建产物并反向代理 `/api/` 到 `api:8000`，带 `/healthz` 健康检查 |
| `api` | 仅容器内 `8000` | FastAPI 后端，镜像内置 `HEALTHCHECK`（`GET /api/health`） |
| `ollama` | 仅容器内 `11434` | 本地视觉模型服务（`ollama/ollama:0.40.26`，多架构，支持 ARM64） |
| `ollama-pull` | 一次性 | 联网时拉取打标模型 `qwen2.5vl:7b`；离线/失败只提示，不影响演示数据浏览 |

- 后端镜像 `python:3.12-slim-bookworm`、前端 `node:22-alpine` + `nginx:1.27-alpine`，均为多架构基础镜像（amd64/arm64）。
- 依赖由 `requirements.lock` 精确固定；构建时预下载语义检索 CLIP 权重，容器离线也能做语义/以图搜图（预下载失败不阻塞启动）。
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

- 统一模型地址：`NAIL_MEDIA_OLLAMA_URL`（默认 `http://127.0.0.1:11434`，compose 内默认 `http://ollama:11434`）。
- 能力检测接口：`GET /api/ai/status`
  - `mode`: `online`（Ollama 可达且打标模型就绪）/ `offline_demo`
  - `ollama`: 地址、是否可达、可用模型列表、打标模型与是否就绪
  - `capabilities`: AI 打标、语义检索、图片文字识别、人脸检测、素材加工开关
  - `demo`: 演示模式、是否已初始化、素材/标签/向量数量
- Ollama 就绪：在「任务管理」或素材管理页启动「补打标签」（`POST /api/jobs` `kind=tags`）即可真实推理。
- 离线时：页面顶部显示「AI 离线演示」标签与提示，仍可浏览演示数据、已生成标签与人工审核；语义检索不可用时 `GET /api/search?q=...` 返回 503 中文建议（改用颜色/款式/甲型/图片文字筛选）。
- 复用宿主机 Ollama（跳过容器模型拉取）：

```bash
NAIL_MEDIA_OLLAMA_URL=http://host.docker.internal:11434 docker compose --profile demo up -d
```

## 运行隔离（D04）

- `NAIL_MEDIA_DEMO_MODE=1` 时禁用：真实采集任务与生产流水线、采集任务配置修改、采集调度、平台扫码登录、COS 上传/删除/永久删除、云端互动数据同步（返回 403 中文原因）。
- 交互定时同步由 `NAIL_MEDIA_DISABLE_SCHEDULER=1` 关闭；素材加工开关 `NAIL_MEDIA_EDITING_ENABLED=0` 默认关闭。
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
```

浏览器侧访问 <http://localhost:18080>：数据总览（含 AI 能力状态）、素材管理（列表/详情/人工审核/标签筛选）、智能检索（语义/文字/条件）、任务管理（补打标签）。验收记录见 `sdd/changes/active/CHG-20261229-001-docker-demo-deploy/evidence/`。
