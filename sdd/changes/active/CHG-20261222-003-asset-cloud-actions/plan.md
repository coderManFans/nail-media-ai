# 技术方案：素材管理集成云端操作

## 目标
把云端上传能力并入素材管理；列表支持单条/批量上传，详情支持单条上传与删除；删除同时覆盖云端与小程序端。

## 非目标
- 不改动云函数 deleteWork 与小程序端代码（本轮只动工作台）。
- 不执行真实云端写入（默认 dry-run，显式授权才写）。

## 数据流
1. 上传：素材列表勾选/详情单条 → POST /api/cloud/upload {shas} → 只传这些素材。
2. 删除：POST /api/cloud/delete-assets {shas} → 删 nails/ 云端对象 + 权威源剔除 + 重发 works.json + 追加 deleted_marks。
3. 小程序端：下次启动拉新 works.json 下架；本地按 deleted_marks 过滤防旧清单复活。

## 文件变更
- works_manifest.py：append_deleted_marks 纯函数。
- cloud.py：CloudUploadInput.shas、AssetDeleteInput、run_delete_assets、_cloud_keys_for_shas、/api/cloud/delete-assets。
- useWorkspace.ts：移除独立菜单；cloudUpload/cloudDeleteAssets 与状态。
- Media.vue：表格视图 + 勾选批量上传/删除 + 行内单条上传/删除 + 嵌入 CloudUpload。
- AssetDialog.vue：详情单条上传/删除按钮。
- App.vue：移除独立云端上传菜单渲染。
- 测试：test_asset_cloud_actions.py（10 项）、契约基线 47→48、菜单契约更新。

## 安全闸门
- 真实删除需 ctx.check_write + confirm_authorized；dry-run 不写。
- 云端 key 限定 nails/ 前缀；标记按 sha 去重；响应不含凭证。

## 回滚
- 权威源与 works.json 覆盖写，回滚从 git 取回 config/works-source.json 重新发布。
