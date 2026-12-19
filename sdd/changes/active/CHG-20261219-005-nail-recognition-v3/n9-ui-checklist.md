
## 13. 图片点击放大（负责人要求，2026-12-19）

| 位置 | 处理 |
|---|---|
| 素材详情弹窗主图 | 由 `<img>` 改为 `el-image`：`preview-src-list` + `preview-teleported` + `hide-on-click-modal` + `z-index=3000`（高于弹窗），`fit=contain` |
| 手足部位复核「确认部位」弹窗 | 同步加放大预览与 `cursor: zoom-in` |
| 识别复核队列 / 单张试用 / 执行历史 | 原已支持点击放大，保持不变 |

测试：`tests/AssetDialog.spec.ts` 新增 1 例，断言 `previewSrcList` 指向该素材图片、
`previewTeleported=true`、`zIndex=3000`（避免被弹窗遮住）。

验证：vitest 23 passed、`vue-tsc` 无错误、`npm run build` 成功。
