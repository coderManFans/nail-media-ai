# 源码基线与影响分析
- `nail_media/api/application.py` 使用 ROUTERS + register(app, ctx)，新增 router 不另起服务；`api/context.py` 的 db() 是只读连接，写操作必须单独 repo 连接；check_write 要求 NAIL_MEDIA_ENABLE_WRITES=1 且 Origin 在白名单。
- `nail_media/common/production_lock.py` 使用 fcntl 非阻塞文件锁，支持 inherited_fd；编辑 worker 必须复用，不能嵌套重复获取。`task/local_jobs.py` 固定 argv 无 shell；`task/postprocess.py` 不增加编辑阶段。
- `repository/catalog.py` 读取 crawler_assets(sha256,phash,payload)，图片来源授权可能 unknown；不改变原表主键。`tool/media/image_processing.py` 已有 inspect_image / similar，保留接口。
- `api/routers/cloud.py` 已有 upload/delete/delete-assets/permanent-delete/deleted-marks；`service/cloud/works_manifest.py` 通过 URL 中 SHA 删除作品，必须改成兼容 source identity；`scripts/publish_works.py` 使用权威源 config/works-source.json。
- CHG-20261222-004 规定 work id=cloud_<原图sha前12位>，互动依赖它。不得用成品 SHA 生成作品 ID。现有交互同步、用户标签和 AI 标签保持分离。
- `service/recognition/skill_loader.py`、`nail-media-skills/nail-image-recognition` 是现有 Skill 组织参考；不得修改 V3 默认策略或 manual_tags。
- `frontend/src/composables/useWorkspace.ts`、App.vue、Assets.vue、AssetDialog.vue、CloudUpload.vue 为入口；现有测试含 test_package_layout.py（HTTP 契约数量基线）、test_works_manifest.py、test_interaction_sync.py。
- pyproject Python>=3.12，Pillow 已依赖，vision/ocr/api/cloud 为 optional extras。新增 editing/ editing-ai extras，模型依赖隔离。
