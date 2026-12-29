# language: zh-CN
功能: Docker 演示部署与验收（D01–D06）

  @DEPLOY-BR-001
  场景: 容器镜像固定依赖、支持 ARM64、带健康检查与 Nginx 代理
    假如 后端镜像使用多架构 python:3.12-slim-bookworm 且依赖由 requirements.lock 精确固定
    并且 后端镜像内置 /api/health 健康检查
    当 前端镜像由 node:22-alpine 构建并由 nginx:1.27-alpine 提供 18080 端口服务
    那么 nginx 把 /api/ 反向代理到 api:8000 且写白名单包含 http://localhost:18080

  @DEPLOY-BR-002
  场景: 独立 Demo 数据卷自动初始化且导入去重
    假如 演示数据卷为空
    当 首次启动执行演示数据初始化
    那么 导入样例图片并聚类，写入 demo-seed.json 报告，不触碰宿主素材库
    并且 再次启动幂等跳过，重启后数据保留
    并且 导入重复图片时精确重复与近似重复分别计数且不落库

  @DEPLOY-BR-003
  场景: 统一 Ollama 地址与能力检测，离线明确标识
    假如 通过 NAIL_MEDIA_OLLAMA_URL 指定模型地址
    当 查询 GET /api/ai/status
    那么 模型就绪时返回 online 与 AI 在线提示并允许真实打标
    并且 模型不可达或未就绪时返回 offline_demo 与「AI 离线演示」提示，演示数据仍可浏览
    并且 语义检索模型不可用时返回 503 与可执行的中文检索建议

  @DEPLOY-BR-004
  场景: 演示模式运行隔离
    假如 NAIL_MEDIA_DEMO_MODE=1
    当 请求 COS 上传/删除或互动云同步
    那么 返回 403 中文原因，只读接口仍可用
    并且 采集任务配置/调度/登录/执行在演示模式下可用
    并且 构建上下文与 compose 不包含 Cookie、账号与云端密钥

  @DEPLOY-BR-005
  场景: 一键启动演示栈
    当 执行 docker compose --profile demo up -d --build
    那么 启动 api、web、ollama 与模型准备服务
    并且 浏览器访问 http://localhost:18080 可用，演示数据独立存放在命名卷

  @DEPLOY-BR-006
  场景: Docker 环境端到端验收
    假如 全新环境首次启动（或已有演示数据卷重启）
    当 导入图片、执行 AI 标签、人工审核并检索
    那么 首次启动有演示数据，重启数据不丢，导入去重正确
    并且 AI 标签、人工审核与检索结果正确，离线时前端明确标识
