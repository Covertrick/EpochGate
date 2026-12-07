# Phase 0 历史数据完整性

审计对象为 2026-11-18 归档于 `results/runtime/correctness/after/` 的 360 个单格 JSON。三臂各 120 格，按 `task | fault | repeat` 连接后形成 120 个 cluster。这里的 120 是同一批数据的配对视图。后续的 `e4-repeat`、`e4-smoke` 和其他实验的注册表及 SQLite 文件均未并入。

- 使用 `experiments/historical_audit/raw_manifest.csv` 中的 SHA-256 校验 363 个文件，包括 360 个逐格 JSON、JSONL、summary 和 Cordis patch，全部匹配。
- 按单格键逐条比较逐格 JSON 和 JSONL。360 条完整对象均相同。所有单格均为 completed、已评分且原 `terminal_correct` 为布尔值。每个 cluster 恰有三个臂。
- 生成审计 CSV 前后，对 `after/` 下的文件做路径和 SHA-256 快照，结果相同。原始评分、失败记录及故障标签保留原样。
- 读取归档代码使用同时包含这 360 格的提交 `93a11ea`，并与当前 `649505c83585688327b44ed2b5fd5f53774af892` 核对。源码与归档事件相互印证处列在代码审计。归档没有逐格执行构建哈希。
- 旧运行器导出 JSON 后关闭数据库并清理工作目录。当前批次的 `e4/work/` 为空，历史清单中也没有这批的 `ledger.sqlite` 或 `sink.sqlite`。可以核对导出的账本摘要，无法查询原始逐格 SQLite 事务或独立重算提交时的授权、重复应用和非法效果。
- 旧数据没有共同冻结 Proposal 的证据，也没有完整工具请求/响应帧、真实崩溃和重启遥测、提交时 Authority 与版本快照。审计字段使用 UNAVAILABLE 表示证据缺失。

从仓库根目录用 `python experiments/e4_fair_repair_v2/audit/build_phase0.py` 可重建五个 CSV。生成器仅读历史输入，将产物写入本目录。
