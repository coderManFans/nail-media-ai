# 计划：云端动态作品清单（免提审下架）

## 目标
把小程序作品清单从静态打包改为云端直链 JSON。删图后只需在工作台删除云端对象并重新发布 works.json，小程序下次启动自动生效，无需重新提审发布。

## 非目标
- 不执行真实云端发布与小程序重新提审（无凭证环境默认 dry-run）
- 不配置 request 合法域名（用户需在 mp 后台手动把 COS 域名加入 request 合法域名）
- 不改动评分/收藏/互动等本地用户数据的存储结构
- 不改变 CHG-001 上传与 CHG-003 删除的核心逻辑，只复用

## 采用方案
1. **权威源**：把小程序现有 `utils/cloud_works.js` 的 331 条作品复制成 `config/works-source.json`（进 git），作为工作台唯一权威清单源，避免从 catalog 重生成导致标题/分类偏移。
2. **工作台服务** `nail_media/service/cloud/works_manifest.py`（纯函数，无网络）：
   - `build_works_payload(source_works)`：稳定序列化 works 数组为 JSON 字节。
   - `remove_works_by_sha(works, shas)`：按 sha 剔除作品（从图片 URL 解析 sha），返回新数组 + 剔除数。
   - `sha_from_image_url(url)`：从 COS 图片 URL 提取 sha。
   - `publish_works(client, payload, key, authorized, dry_run)`：授权闸门 + dry-run 不写 + 上传（复用 make_cos_client 的 put_object）。
3. **CLI** `scripts/publish_works.py`：`--dry-run` / `--confirm-authorized` / `--source` / `--key`（默认 `meta/works.json`）。
4. **删除联动**：扩展 `scripts/delete_from_cloud.py`，删除成功后（非 dry-run 且有 `--sync-manifest`）调用 remove_works_by_sha 更新源清单文件并发布 works.json。
5. **小程序** `utils/store.js`：新增 `refreshWorksFromCloud()`，用 `wx.request` 拉 `meta/works.json`（HTTPS 直链）；成功时覆盖 WORKS_KEY 中的 seed 作品、保留 seed=false 用户作品；失败回退本地。在 `app.js` 的 `onLaunch` 调用。

## 关键设计
1. 独立前缀 `meta/`：works.json 放 `meta/works.json`，不进 `nails/` 孤儿检测，也不被删除白名单误删（DEL-BR-002 延续）。
2. 用户数据隔离：云端清单只替换 seed 作品；用户手动添加（seed=false）、评分、收藏、互动按 id 保留（DYN-BR-004）。
3. 授权闸门分层：发布走显式授权 + dry-run（DYN-BR-002），删除联动复用 CHG-003 的闸门。
4. 可测性：works_manifest 全纯函数；小程序逻辑用静态契约测试（校验 store.js 含 refresh/回退/保留用户数据分支），真实 wx.request 由真机验证。

## 影响范围
- 新增 `config/works-source.json`（331 条作品源清单）
- 新增 `nail_media/service/cloud/works_manifest.py`
- 新增 `scripts/publish_works.py`
- 修改 `scripts/delete_from_cloud.py`（删除联动）
- 新增 `tests/test_works_manifest.py`、`tests/test_miniapp_dynamic_manifest.py`
- 修改小程序 `utils/store.js`、`app.js`

## 风险
- 无真实凭证，真实发布 works.json 无法端到端验证；只验证生成/剔除/闸门/dry-run。
- 小程序 wx.request 需在 mp 后台配置 request 合法域名（COS 域名），否则真机拉取失败会回退本地清单（功能降级但不崩）。
- works.json 为公有读，清单内容（标题/描述/来源）对公网可见，与图片直链同级别，无额外敏感数据。
