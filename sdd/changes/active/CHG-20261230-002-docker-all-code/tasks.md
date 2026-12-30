# Tasks — CHG-20261230-002-docker-all-code

- [x] T01 注册 DEPLOY-BR-008 与变更集，补齐 Docker 全功能验收环境改造（skills 入镜像、编辑开关/模型白名单、入口迁移/worker、文档）
- [x] T02 单元测试：`tests/test_docker_demo.py::test_d08_demo_container_is_also_editing_acceptance_env`、`tests/test_editing_capabilities.py::test_allowed_hosts_env_permits_explicit_host_only`；全套回归
- [x] T03 合并全部代码到 main 并用 `NAIL_MEDIA_EDITING_ENABLED=1` 重建/启动 Docker 栈
- [ ] T04 容器运行验收：api/web healthy、编辑能力与云端对账接口、前端菜单/页面、worker 运行；记录 evidence/T02.md
