# 计划：小程序后台删除联动云端

## 背景与约束
- 小程序管理后台删除当前只调 `store.removeWork()` 写本地 storage，不动云端、不同步工作台，且 seed 作品下次启动会被云端清单复活。
- COS 密钥绝不能进小程序包（可反编译），也不写进云函数源码。云函数用 wx-server-sdk 的临时凭证操作同一云开发环境（env `chilly-sloth-d3g866iwx1c812c87`）的云存储，天然具备权限。
- 图片与 works.json 都在该环境的 COS 存储里；公有读直链供小程序与工作台读取。

## 数据流
1. 美甲师在 admin 页删除 → `store.removeWork(id)` 本地移除 + `store.markWorkDeleted(sha)` 本地打标。
2. `admin.js` 调云函数 `deleteWork({sha, key, passcode})`。
3. 云函数：校验口令 → 校验 key 白名单（`nails/` 前缀 + 64 位 hex sha + 合法扩展名）→ `cloud.deleteFile` 删图 → 下载 `meta/works.json` 剔除作品并覆盖上传 → 追加 `meta/deleted_marks.json`。
4. 其他用户下次启动 `refreshWorksFromCloud` 拉新清单，已删作品不再出现（免提审）。
5. 本机 `refreshWorksFromCloud` 合并时按本地删除标记过滤，即使拉到旧清单也不复活。
6. 工作台 `sync_deleted_marks.py` 拉 `deleted_marks.json`，从 `config/works-source.json` 剔除已删作品，防止下次 publish 复活。

## 文件变更
- 云函数：`cloudfunctions/deleteWork/index.js`、`package.json`（小程序项目）。
- 小程序：`utils/store.js`（删除标记 + 合并过滤）、`pages/admin/admin.js`（调云函数）、`app.js`（云开发初始化，若尚未）。
- 工作台：`nail_media/service/cloud/works_manifest.py`（增 apply_deleted_marks 纯函数）、`scripts/sync_deleted_marks.py`（CLI）。
- 测试：`tests/test_admin_cloud_delete.py`（静态契约 + node 注入 mock 跑云函数纯逻辑 + 工作台同步纯函数）。
- SDD：本 Change Set 全套 + 规则注册。

## 安全闸门
- 云函数校验管理口令（来自小程序本地 ADMIN_PASSWORD，与后台一致）。
- key 白名单：仅 `nails/<sha>.<ext>`，拒绝任意路径。
- 单次删除数量上限，防止误删全库。
- 工作台同步命令 dry-run 默认、需显式授权才写权威源。

## 验证
- 测试先行红灯 → 实现 → node 注入 mock 跑云函数纯逻辑 → 工作台 pytest → SDD 校验 → build。
- 云函数经 CLI 部署到真实云环境（写操作，需凭证已登录）。
- 不执行真实删除（不可逆），真机云函数触发留给用户验收。
