# N03 证据：Skill 打包、加载器与多图可行性

日期：2026-12-19　策略：`nail-image-recognition@0.1.0`，哈希 `8c6dcade…b77ceb9`

## 1. 打包结果

`nail-media-skills/nail-image-recognition/`（18 个受控文件）：

| 目录 | 文件 |
|---|---|
| 根 | `SKILL.md`（frontmatter: name/description/version）、`manifest.json`（version + 逐文件 sha256 + 聚合 hash） |
| `references/` | `rules.md`（v0.2 摘要，注明权威源） |
| `prompts/` | `recognize.md`（IMAGE_0 约定、轮廓优先、禁颜色/款式推断）、`review.md`（先独立证据再比对冲突字段） |
| `schemas/` | `output.schema.json` |
| `assets/` | 8 类示意图 + `index.json`（全部 `approved=false`） |
| `examples/` | `valid.json`、`ambiguous.json`、`invalid_single_nail.json` |
| `scripts/` | `build_manifest.py`、`validate_output.py`（薄封装，调用业务校验器） |

## 2. 加载器（`nail_media/service/recognition/skill_loader.py`）

- 只读 `manifest.json` 声明的文件，逐文件校验 sha256 + 聚合哈希；
- 拒绝：`UNSAFE_PATH`（绝对路径/`..`/反斜杠/越界 resolve）、符号链接、`MISSING_FILE`、`HASH_MISMATCH`、`VERSION_MISMATCH`、`MISSING_MANIFEST`、`INVALID_MANIFEST`、`UNKNOWN_RESOURCE`；
- **不 import、不 exec** Skill 内代码，`scripts/` 仅面向人/CLI；
- 返回 `frozen` 的 `LoadedSkill`，暴露 `prompt()/reference()/output_schema()/assets()`。

测试：`tests/test_skill_loader.py` 13 例（含篡改、删文件、路径穿越、软链、版本不符、非法 manifest、示例驱动校验）。

## 3. 多图可行性（真实推理，独立于 pytest）

探针：`evidence/n03_multi_image_probe.py`（合成字母图，避免任何业务数据）
模型：`qwen2.5vl:7b`，`temperature=0`，一次请求两张图

| 发送顺序 | 期望 | 实际 | 顺序正确 |
|---|---|---|---|
| A, B | A,B | `A,B` | ✅ |
| B, A | B,A | `B,A` | ✅ |
| C, D | C,D | `C,D` | ✅ |

结论：支持一次请求多图，且能按发送顺序引用 → REC-BR-005 的"参考图作为有序多模态输入"可实现，无需降级为纯文字规则。
局限：只证明"多图/顺序"能力，**不证明**参考图能提升甲型判别力（后者需 N05/N10 评测）。

## 4. 未执行

- 真实美甲图上的参考图增益实验；
- 生产链路接入（本轮不接）；
- Skill 与 V2 并存的降级策略实现（REC-BR-006 仅覆盖加载失败路径）。
