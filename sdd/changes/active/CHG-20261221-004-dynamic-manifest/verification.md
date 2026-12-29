# 验证证据

状态：PASS（工程验证已执行，2026-12-21）

## 工程验证（已执行）
| 命令 | 结果 |
|---|---|
| `.venv/bin/python -m pytest tests/test_works_manifest.py tests/test_miniapp_dynamic_manifest.py -q` | 7 passed |
| `.venv/bin/python -m pytest -q`（全量） | 711 passed, 3 warnings |
| `.venv/bin/python -m pytest --collect-only -q > /tmp/sdd-nodes.txt` | 713 节点 |
| `python sdd/scripts/validate.py --collected /tmp/sdd-nodes.txt` | errors 0 |
| `cd frontend && npm test -- --run` | 6 files / 52 tests passed |
| `cd frontend && npm run build` | 成功 |
| `node --check app.js && node --check utils/store.js`（小程序） | 语法通过 |
| `scripts/publish_works.py`（无授权） | 拒绝执行，退出码 2 |
| `scripts/publish_works.py --dry-run` | works 331 / 197803 bytes / written=false，未写云端 |
| `scripts/delete_from_cloud.py --mode explicit --key nails/<真实sha>.jpg --dry-run --sync-manifest` | would_remove_works=1，remaining=330，未删对象未写文件 |
| 真实凭证 `scripts/publish_works.py --dry-run` | 331 条、197803 bytes、written=false |
| 真实凭证 `scripts/publish_works.py --confirm-authorized` | 331 条、written=true，发布成功 |
| 匿名 `curl https://.../meta/works.json` | HTTP 200 / 197803 bytes / Content-Type: application/json / 331 条作品 |

## 真实云端发布（已执行）
- 2026-12-21 真实发布 works.json 到 `meta/works.json`，匿名访问 HTTP 200、Content-Type 正确、331 条作品齐全。
- 修复真实发布暴露的缺陷：COS SDK put_object 不接受 `Header` 参数，抽出 `map_put_headers` 把 Content-Type→ContentType、x-cos-meta-* 保留；提交 69c1ad3，补测试守护。

## 真机验证（未执行）
- 用户需在 mp 后台把 COS 域名加入 request 合法域名；未配置时真机拉取失败会回退本地清单（功能降级不崩）。
- 小程序 wx.request 拉取、覆盖 seed 作品、保留用户数据的行为由静态契约测试守护源码分支，真机行为待验证。
- 权威源 `config/works-source.json` 为当前 331 条作品快照；删除联动会写回该文件并重新发布 works.json。

## 说明
- DYN-BR-001..004 规则状态为 pending_verification（工程验证通过，真实发布/真机未验收）。
- 工作台提交在独立分支 feat/cos-upload，未合并；小程序代码提交到 Gitee。
