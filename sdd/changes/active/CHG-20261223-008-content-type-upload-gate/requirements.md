# 需求：内容类型识别与云端可见门槛

## 背景
负责人反馈两张图片本应是「制作过程」，但现有模型把它们标成了「美甲成品」：
- `3276bca7c245...`：画面文字“这里整手需要全部刷上封层”，是教程步骤图。
- `35f778333baa...`：单指特写，旁边有工具/玻璃瓶容器，是制作过程。

同时负责人要求：云端上传只允许「内容类型 = 美甲成品（finished）」的图片，并保证小程序只看到成品。

## 验收条件
1. 主模型提示词必须先判内容类型；出现涂抹/照灯/打磨/贴钻等操作、工具/瓶罐/玻璃瓶/容器/照灯、教程步骤字幕或半成品痕迹时判 process，不能仅凭甲面完成度高判 finished。
2. 对主模型判为 finished 的图片追加一次聚焦复核；只有明确没有工具、瓶罐、操作或步骤文字才保留 finished，否则降级为 process。
3. 图片文字（OCR）或描述/视觉证据命中明确制作过程线索时，finished 自动纠正为 process：记录 `content_type_original`、`content_type_source`、复核原因 `content_type_process_evidence`，清空成品专属标签并置 `need_review=true`、`recommendation_eligible=false`。
4. 上传清单与 `/api/cloud/status`、`/api/cloud/upload`、`scripts/upload_to_cloud.py` 只纳入 `content_type=finished` 且满足既有合格条件的素材；process/product/unrelated/unknown 及缺失 content_type 的历史标签一律排除。
5. 云端作品清单发布 `scripts/publish_works.py` 只发布原图身份全部为 finished 的作品，剔除 process/未知/缺失标签作品并报告数量；人工标签覆盖 AI 结果。
6. 不覆盖人工标签、不删除历史素材；真实 COS 发布仍需显式授权，本次仅验证 dry-run。
