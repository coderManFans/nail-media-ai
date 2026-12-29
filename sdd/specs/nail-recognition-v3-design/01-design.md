# 架构及业务规则
## 流程
```mermaid
flowchart TD
 A[素材 SHA 校验] --> B[V2 内容及部位识别]
 B --> C{清晰成品?}
 C -->|否| D[保持未知]
 C -->|是| E[选择可见指甲及局部 ROI]
 E --> F[甲型甲长专项推理]
 F --> G[证据与契约校验]
 G --> H{歧义或冲突?}
 H -->|是| I[专项复核或人工审核]
 H -->|否| J[版本化候选结果]
 I --> J
 J --> K[验收后切换有效版本]
```
## 规则
NR-001 非清晰成品不得填甲型甲长；手足分别识别，混合不强制统一。
NR-002 轮廓优先，装饰、颜色不得决定甲型；甲床长不等于延长甲。
NR-003 至少一个可辨识指甲才输出非未知；只有单指证据标记 SINGLE_NAIL，进入审核；多指明显不一致标记 MIXED，不自动入库为统一类别。
NR-004 几何工具只接收可靠定位后的关键点；缺失、遮挡、透视严重返回不可测量。不能从模型自评置信度推导真实概率。
NR-005 参考图是有序多模态输入，目标图与参考图明确编号；先验证模型是否支持多图，失败降级到文字规则并记录。
NR-006 Skill 更新需生成内容哈希，运行固定版本；卸载不删除工具，缺失 Skill 时 V3 明确失败或使用显式配置的 V2，禁止静默降级。
NR-007 人工标签优先，候选结果不得覆盖人工标签；评测不得使用 AI 自己的标签作真值。
## 契约及存储
保留 TagsV2 输出作为展示投影。新增专项 RecognitionOutput，单指证据、候选标签、审核原因独立。现有 image_tags 可存 v3:<strategy_hash> 投影，禁止 force 覆盖已验收历史；新增 append-only recognition_runs 记录每次推理及原始输出。审核采用 run_id 关联，避免现有队列复合主键覆盖历史。见 migration.sql（候选，先审查实际迁移入口）。
## 接口
RecognitionService.recognize(path, model, strategy_version)->RecognitionOutput；SkillLoader.load(version)->不可变资源快照；VisionAdapter.infer(prompt, ordered_images, schema)->raw；Geometry.measure(points)->ratio/不可测量；Validator.validate(output)->issues；Evaluation.evaluate(dataset, predictions)->metrics。业务代码直接调用工具，不导入 Skill 脚本。
