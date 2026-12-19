# 真实推理证据（2026-12-16，qwen2.5vl:7b，本机 11434）

命令：`.venv/bin/python` 直接调用 `nail_media.tool.llm.ollama_client.analyze(path)`

| 素材 SHA 前缀 | 改前 nail_part | 改后 nail_part | 改后 visual_evidence 片段 | 耗时 |
|---|---|---|---|---|
| 0dd3850c3b | foot | hand | 图片显示了两只手的指甲，指甲上涂有红色和透明的指甲油，部分指甲上有碎钻和… | 7.8s |
| 1c7b3f2082 | foot | hand | 图片显示了一只手的特写，指甲上涂有透明和粉色渐变的指甲油，并装饰有碎钻。 | 6.5s |
| 21bc9b8677 | foot | hand | 图片中可以看到手指上涂有透明的指甲油，并且在指甲上装饰有珍珠饰品… | 13.5s |
| 2878ec4c5a | foot | hand | 图片显示了美甲师正在为顾客的指甲上色和装饰。顾客的指甲上已经涂有黑色、金… | 10.3s |

对比实验（改前提示词，同 3 张图）：全部输出 foot，描述却是"一只手/两只手"，复现了线上现象。
方案对比：
- A 长规则：nail_part 修正为 hand，但 description 被规则文本污染（输出"手/手指/两只手"）→ 弃用。
- C 短解剖规则 + 禁止照抄：4/4 hand，描述正常 → 采用。
- D 先填 part_evidence 再填 nail_part：3 张里 1 张出现证据"手"但结论 unknown 的自相矛盾 → 弃用。
