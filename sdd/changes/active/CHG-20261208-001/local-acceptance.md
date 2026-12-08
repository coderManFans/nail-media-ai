# V0.3.1 本地验收手册

## 准备
停止正在运行的采集、加工、API 服务。检查 git status，保留本地配置，不使用 reset --hard。备份 runtime/media-library（含 SQLite、图片和视频）及 config。空间不足时至少备份停止写入后的数据库和配置。

```bash
git fetch origin
git switch sdd/ui-structured-display-policy
git pull --ff-only origin sdd/ui-structured-display-policy
source .venv/bin/activate
python -m pip install -e '.[test,api,crawler]' numpy
python -m pytest -q
python sdd/scripts/ui_validate.py --strict
```

首次切换若本地分支不存在，使用 git switch --track origin/sdd/ui-structured-display-policy。遇到本地修改冲突先保留修改，不强制覆盖。

## 启动
终端一（仓库根目录）：
```bash
NAIL_MEDIA_ROOT=runtime/media-library NAIL_MEDIA_ENABLE_WRITES=1 python -m uvicorn nail_media.api:app --host 127.0.0.1 --port 8000
````
终端二：
```bash
cd frontend
npm install
npm run dev -- --host 127.0.0.1
```
打开 Vite 输出的本地地址。写操作使用已允许的 5173/5174 端口。真实采集仅在获得授权后执行，使用小批量。

## 验收清单
| ID | 操作 | 预期 |
|---|---|---|
| L01 | 打开任务管理及采集设置 | 页面职责不同 |
| L02 | 百度授权采集 3 张 | 结构化执行报告，失败与新增数量区分 |
| L03 | 修改关键词后再次执行 | 旧批次快照不变 |
| L04 | 打开批次详情 | 素材预览、时间、来源、去重结果 |
| L05 | 按任务、批次、关键词、日期组合查询 | 无重复素材，匹配同一采集事件 |
| L06 | 查看历史素材 | 未知来源或时间明确显示，不伪造 |
| L07 | 打开颜色、款式、甲型新增弹窗 | 无冗余所属分类 |
| L08 | 打开素材详情 | 结构化表单，无高级 JSON 编辑 |
| L09 | 启动手足专项识别，限制 3 张 | 只处理异常素材，保留原标签 |
| L10 | 对比图片、原部位及候选，确认正确候选 | 人工标签保存，其他标签保留 |
| L11 | 重复确认或尝试覆盖人工标签 | 拒绝覆盖 |
| L12 | 启动专项任务后取消 | 任务结束后锁释放 |
| L13 | 查看已知手部、足部及未知样本 | 记录实际准确性，不以置信度代替人工真值 |

记录实际结果、截图、日志、Commit。未运行项标记 NOT_RUN。真实下载失败不绕过平台限制。V0.4 小红书/抖音实时搜索不在本轮范围。专项候选为 unknown 不直接确认；候选列表拒绝及重新指定操作尚未完整实现。来源详情最多显示最近24条，视频预览未完整实现。HTTP统计为日志事件。未测量真实模型准确率。

## 发布
全部必要验收通过或用户明确接受遗留风险后，才批准 PR #5 合并并更新规格基线。
