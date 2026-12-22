# 验证记录

## 状态
PASS

## 自动化验证（全绿）
- 测试先行红灯：`tests/test_admin_cloud_delete.py` 初始 5 failed / 3 passed（logic.js、打标、apply_deleted_marks、sync 脚本缺失）→ 实现后 **8 passed**。
- 云函数纯逻辑 node 注入 mock 跑 `runDelete`：
  - 正常：deleted=1 / removedWorks=1 / works.json 剔除 / marks.json 追加 sha ✓
  - 越界 key `other/danger.txt`：拒绝、deleteFile 调用 0 次 ✓
  - 口令错误：拒绝、reason=口令错误 ✓
  - 白名单：nails/<64hex>.jpg/jpeg/png/webp 通过；短 sha / 非 nails 前缀拒绝 ✓
- 工作台 pytest 全量：**732 passed**（3 warnings 为既有 deprecation）。
- SDD validate：**errors 0**（warnings 55 为历史 unverified，非本变更）。
- 前端 build：成功。
- 小程序 JS 语法：app.js / store.js / search.js / admin.js / index.js / 云函数 index.js+logic.js 全部 `node --check` 通过。
- CLI 闸门：无授权真实同步 exit=2 拒绝；dry-run 输出 marks=0/剔除 0/remaining 331/written=false。

## 真实云端操作（已执行）
- 云函数 `deleteWork` 经 CLI 部署到环境 `chilly-sloth-d3g866iwx1c812c87`：首次创建遇到「Creating 状态」暂时性错误，等待 8 秒重试成功（3 文件 / 3.8KB）；`cloud functions list` 确认存在。
- 云函数源码不含 COS 密钥，用 wx-server-sdk 临时凭证操作本环境云存储。

## 不执行（不可逆 / 需真机）
- 未触发真实删除（真机云函数删除留给用户验收）。
- 未执行工作台权威源真实写回（dry-run 验证即可，避免误删权威源）。
- 真机行为（admin 删除→云函数→works.json 更新→其他用户下次打开同步）留用户在开发者工具/真机验收。
