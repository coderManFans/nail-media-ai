# 计划：合格美甲图导出与 COS 批量上传

## 目标
让本地工作台能把已审核合格的美甲图批量上传到云存储，供微信小程序展示真实图片，替代在控制台手工逐张上传。

## 非目标
- 不改造小程序端代码（属于另一个变更，待云环境开通后单独处理）
- 不在本变更内执行真实云上传（环境未开通、无凭证，无法验证）
- 不引入登录/用户体系，不处理评分收藏的跨端汇总
- 不上传视频（首版只做图片）

## 采用方案
1. **导出**：从 `runtime/media-library/catalog.sqlite3` 读 `image_tags`，按 COS-BR-001 过滤，
   关联 `crawler_assets.payload` 取标签/来源，输出 `manifest.jsonl`（每行一条）。
2. **上传**：`cos-python-sdk-v5` 的 `CosS3Client.put_object` 批量上传；凭证（secretId/secretKey/bucket/region）
   仅从环境变量读取；支持 `--dry-run`、`--skip-existing`（HEAD 判断）、`--max-retries`。
3. **元数据**：上传时写入 `x-cos-meta-fileid`（可选，来自环境变量），供小程序端按 cloud fileID 访问。
4. **回填**：上传成功后把 fileID/HTTPS URL 写回 manifest 的 `uploaded` 字段，作为后续小程序数据的输入。

## 为什么不直接在小程序端上传
顾客端只读展示，不涉及上传；管理员在手机上逐张选图体验差且触发隐私声明。生产侧批量上传更契合"工作台生产、小程序展示"的分工。

## 关键设计
1. 凭证零落盘：只从环境变量读，日志/清单只记录 bucket 与 region，不记录密钥（安全规范 + CON-004）。
2. 有限重试：失败重试次数有上限且可配置，不无限重试（CON-005）。
3. 幂等：默认跳过云端已存在对象（HEAD 探测），重复运行不产生重复写入（CON-003）。
4. 授权前置：真实上传需显式确认 `--confirm-authorized`，声明仅上传自有/已授权素材（CON-004）。
5. 可测性：COS 客户端通过依赖注入传入，测试用 fake client，不依赖真实凭证。

## 影响范围
- 新增 `nail_media/service/cloud/export_manifest.py`
- 新增 `nail_media/tool/cloud/cos_uploader.py`
- 新增 `tests/test_cos_manifest.py`、`tests/test_cos_uploader.py`
- 依赖：`cos-python-sdk-v5`（加入 pyproject 可选依赖 `cloud`）

## 风险
- 微信云开发的存储若要求 `x-cos-meta-fileid` 元数据，需环境开通后用真实值验证；本变更只预留接口。
- 441 张图是否全部授权未知，默认不执行上传，需用户确认授权范围后手动触发。
