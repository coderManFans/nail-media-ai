# 架构与运行语义
API → EditingService → SQLite 持久队列 → 独立 CLI worker → ToolRegistry → QualityGate → Derivative → Review → Publication。第二期 Planner 只产出 recipe，不能直接执行工具。保持单机单 worker，API 重启不丢任务；worker 通过 production_lock 与现有采集/识别互斥，忙时排队，不持有 API 请求线程。启动方式 `python -m nail_media.task.editing_worker --root ... --once`，后续 --loop 轮询 2 秒；不要默认自动启动。
## 状态机
Task QUEUED→RUNNING→SUCCEEDED/PARTIAL/FAILED/CANCELLED；按 run 聚合。Run QUEUED→RUNNING→SUCCEEDED/FAILED/CANCELLED；RUNNING 崩溃后 lease 过期且持有 production_lock 才能恢复。Step PENDING→RUNNING→SUCCEEDED/SKIPPED/FAILED/CANCELLED；仅成功且文件 SHA 匹配才可复用。取消是协作式，步骤边界检查，长推理子进程超时终止；不将取消标为成功。失败重试最多2次（仅 transient），无效参数/缺模型不自动重试。每次 claim 增加 fence，更新 WHERE fence=?，旧 worker 无权提交。
## 文件与事务
root/derivatives/<source_sha>/<run_id>/<step_no>-<sha>.webp，临时文件同目录 .tmp，fsync+os.replace 后事务登记；崩溃孤儿只报告，人工清理。路径 resolve 后必须在 root 内，拒绝 symlink 逃逸、非图片、超大像素。原图 SHA 执行前后核验。DB WAL、busy_timeout=5000、foreign_keys=ON，每次连接设置；不跨模型推理持有事务。任务幂等键由 source sha、父版本、规范化 recipe、工具/模型版本构成；显式 force 生成新 nonce。每个素材独立 run；同一任务最多100张。
## 质量门禁
文件可解码、尺寸/格式/哈希符合、裁剪不越界、透明度符合输出、原图未变；质量指标仅提示，不证明款式一致。所有成品初始 PENDING，人工 APPROVED 才能发布；拒绝必须记录原因。AI 评审不能替代人工。默认不自动改色，不做生成式修复、水印去除或原创生成。
