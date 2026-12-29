# 实施任务与验收
|任务|依赖|文件与实施|验收|
|---|---|---|---|
|N01|无|新增 evaluation/nail_recognition，导出 SHA、cluster、V2 结果；人工逐字段确认|无重复泄漏；真值来源明确|
|N02|N01|确认 references 分类边界、长度阈值；保留 tag_schema 枚举|专业人员确认歧义样本|
|N03|N02|安装 skills/nail-image-recognition；新增 SkillLoader，资源哈希、路径安全|缺失资源失败；多图输入顺序测试|
|N04|N02|新增 nail_media/model/recognition_schema.py；复用工具校验|未知、冲突、非法枚举负例|
|N05|N02|新增 nail_media/tool/vision/geometry.py；ROI 检测先做可行性验证|无关键点不可测；不虚构测量|
|N06|N03,N04,N05|重构 ollama_client.py，抽取通用 infer；新增 recognition_service.py；tag_pipeline.py 增加显式 v3 策略|V2 默认行为不变；真实图片 SHA 校验|
|N07|N06|tag_router.py 字段级复核；tag_metrics.py 增加覆盖率、复核率、耗时|冲突进入审核；有限重试|
|N08|N06|SQLite 迁移、追加 run；tag_review.py 关联 run_id；recommendation.py 验证人工优先|事务、并发、回滚、历史保留|
|N09|N08|定位现有审核 API 与前端组件后扩展证据展示和逐字段确认|不默认展示 raw JSON；按 UI 治理验收|
|N10|N07,N09|固定测试集，比较 V2/V3，真实模型评测|报告含准确率、覆盖率、混淆矩阵、成本、失败样本|
## 门禁
目标（待确认）：可判定样本甲型、甲长各>=90%，同时正确>=85%；覆盖率>=85%，未知计入全量准确率分母；另报告已回答准确率。按类别报告样本数及召回率，稀有类别样本不足不得宣称通过。按 cluster 分组切分开发/锁定测试集；测试集不用于参考图或调参。真实推理独立于 pytest。执行 python sdd/scripts/validate.py、pytest、前端类型检查和生产构建，记录命令、退出码、commit；当前 NOT_RUN。
