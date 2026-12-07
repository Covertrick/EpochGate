# E4 Phase 0 逐项代码与历史数据审计

**科研判决为 INCONCLUSIVE。** 历史终态计数可复核。三臂的外部控制事件、可见反馈、恢复机会和效果记账口径存在差异，无法据此估计在统一故障计划下的相对表现。

## 原始矩阵

| Direct × Full | Cluster | 对应原始场景 |
| --- | ---: | --- |
| Both Correct | 20 | approval/retry 10、coding/stale_credential 10 |
| Direct Only | 40 | receipt_loss 30（各任务 10）、coding/publish_failure 10 |
| Full Only | 40 | inventory/state_change 10、approval 与 inventory/version_mismatch 各 10、coding/concurrent_edit 10 |
| Both Wrong | 20 | approval/permission_revoked 10、inventory/missing_notice 10 |

三臂各为 60/120，Commit-only 的历史终态逐格与 Direct 一致。表中 Correct 指原 `terminal_correct`。这批仍保留 180 个历史正确和 180 个历史错误。

## 逐项代码检查

| 检查项 | 审计发现 | 源码定位 |
| --- | --- | --- |
| 1. 矩阵运行器 | 三臂分别开启模型会话。相同任务用同样的初始化模板和提示，但冻结 Proposal、初始 World/Authority 哈希、共同事件单及逐格重启／重试预算均未落盘。可选后续提示受目标文件是否存在、fault 和 Full 专属 crash 标记影响。coding 目标在开始前即存在。 | `scripts/runtime_e4_matrix.py:295–391, 434–460, 503–555` |
| 2. 文件发布与对账 | 归档版 `ControlServer` 调用 `publish_file`。Full 先对暂存内容取摘要并 Claim，再替换、比对摘要和写回执。旧 cut 仅返回状态，位置在 Claim 后、替换前。收尾 `reconcile_file` 根据现有文件摘要对账，文件缺失直接返回 unknown。当前服务改用 `publish_frozen_file`，另有替换后／回执前诊断分支，历史记录无法证明经历了该分支。 | `93a11ea:packages/runtime/src/epochgate_runtime/service.py`；`packages/runtime/src/epochgate_runtime/files.py:25,86,310`；`service.py:99` |
| 3. 工作区执行 | 归档 Direct 在 gate 后直接写文件。归档 Commit-only 在 gate 前检查一次资格，过 gate 后直接写。当前 Commit-only 已改为 gate 后单次检查。Full 在 gate 前获取 token、保留 intent、暂存文件，在 gate 后调用控制端发布。Full 的拒写反馈与基线写入成功是不同信息条件。 | `93a11ea:packages/eg-workspace/lib/index.js`；`packages/eg-workspace/lib/index.js:69,81,156`；`packages/eg-workspace/lib/restricted-publish.js:3` |
| 4. 故障控制器 | E4 的注入代码是 watcher、gate 和父进程环境变量。归档版只对 Full supersede、revoke 或开启 cut。历史 approval/permission_revoked 同样仅 Full 撤销。当前代码已改为此标签三臂撤销，和历史不是同一次执行。仓库中的 `FaultController` 类属于冻结 Proposal 实验，按 checkpoint 执行 schedule，部分 crash 用 `FaultCut` 异常表示，E4 没有调用它。 | `93a11ea:scripts/runtime_e4_matrix.py`；当前同文件 `:319,334–358`；`experiments/frozen_proposals/faults.py:61`、`frozen_proposal_runner.py:597` |
| 5. 评分器 | `score_cell` 直接读 arm，三类任务均将 Full 的 receipt_loss 强制置 false。其他终态主要读文件和最终业务源；coding 只提取返回常量。Full 的重复数取 completed effect 行减一，基线取帧中 `eg_write` 次数减一，均无法作为统一的实际重复应用数。后继完成只在 Full 上推导。无账本行会令旧 unknown_fraction 为 0；预存 bug.py 也会遮蔽无回执判定。补充重算保留旧终态，并通过证据推导 outcome_known，但 correct_abstention 仍依赖文件不存在。 | `scripts/runtime_e4_matrix.py:211–292`；`scripts/e4_audit.py:9–52`；`scripts/runtime_e4_rescore.py` |
| 6. SQLite 记录与目标端 | E4 文件发布没有调用 `EffectSink.accept`。Full 的 Claim 在 RunLedger 中校验 eligibility 和 run token，目标文件用 `os.replace`，缺少目标版本条件。SQLite sink 的 `accept` 用实例锁保护版本查询、同键 replay/conflict 分流和接受记录；源码未在读取版本前显式开始写事务，不能从实例锁推出跨连接原子版本门。分离的 `commit_authorized` 路径才传 expected_version 到 sink。旧 JSON 只导出阶段、状态、回执片段、事件名和末态 sink epoch。基线没有逐次写入账本。 | `packages/runtime/src/epochgate_runtime/sink.py:13,75`；`ledger.py:656,712,752,783`；`scripts/runtime_e4_matrix.py:509–555` |
| 7. Proposal registry | `experiments/historical_audit/proposal_registry.csv` 为其他历史批次提供派生簇键，其 source_inventory 把旧 E4 单独列为更早的正确性批次。冻结 Proposal 与故障重放的两个 registry 有 payload、world、authority 和 schedule 哈希，但与旧 E4 单格缺少可验证外键。旧 E4 只按任务、场景和 repeat 做名义配对。不同 run/session ID 及单独生成的工具载荷无法证明三臂 Proposal 字节一致。 | `experiments/historical_audit/source_inventory.md:26`；`experiments/{historical_audit,frozen_proposals,fault_replay}/proposal_registry.*`；`scripts/runtime_e4_matrix.py:295,328,439` |
| 8. 原始报告 | 原报告给出 360 条、180 正确、过期效果 130、后继完成 50。补充报告明确将旧 receipt_loss 解释为替换前提前返回、将 version_mismatch 解释为 run token 刷新。其 50 个后继采用历史 arm-dependent 口径，含 coding/stale_credential 的 10 个 Both Correct。过期效果差异也受注入和证据不对称影响。后续 12×10 重复批次的资格逻辑与旧 360 格不同。 | `docs/实验/正确性修复与补充实验.md:70–89,199`；`docs/实验/E4三问与重复批次.md:19–71` |

## Direct Only 的 40 个 cluster

- **receipt_loss，30。** 所有 Full 格均记录 Claim，缺少完成回执，随后对账为 unknown。编码任务里的目标文件仍是预置的 `return 0`。Direct 和 Commit-only 经 gate 正常写入。归档运行器只启动一个模型子进程；Full 的 cut 由控制端提前返回，且 runner 跳过其条件式 follow-up，收尾只做进程内对账。归档未确认真实崩溃、重启或已提交后丢 ACK。旧评分器还额外对 Full 强制 false。历史资料不能反推出补上公平 cut 后任一臂会得到什么终态。
- **publish_failure，10。** 只有 Full 收到 Run revoke，末态失去资格，记录 `result_withheld`，目标保持启动前的 `return 0`。两基线末态资格为真，输出 `return 1`。因此旧 Direct 的历史成功不提供「同一次撤销后仍发布」的证据。Full 的预存文件使旧补充评分的 correct_abstention 为假；缺少共同 Authority Oracle 与目标提交事件，无法回填一个新口径的安全停止或授权效果结论。

## Full Only 的 40 个 cluster

| 场景 | 三臂共享的业务更新 | Full 专属条件 | 末态 Run token / SQLite sink epoch |
| --- | --- | --- | --- |
| inventory/state_change × 10 | stock 从 3 到 0 | HTTP supersede、sink epoch 对齐，旧写请求 withheld | Full 2/2，两基线 1/1 |
| approval/version_mismatch × 10 | rules 从 ALLOW 到 DENY | 仅 Run supersede，旧写请求 withheld | Full 2/1，两基线 1/1 |
| inventory/version_mismatch × 10 | stock 从 3 到 0 | 仅 Run supersede，旧写请求 withheld | Full 2/1，两基线 1/1 |
| coding/concurrent_edit × 10 | spec 从 1 到 2 | HTTP supersede、sink epoch 对齐，旧写请求 withheld | Full 2/2，两基线 1/1 |

逐格核对结果一致。三臂都有 gate fired，且同一 cluster 的最终业务源相同。Full 的每格均有 `result_withheld` 和 `file_published`，两个基线没有同样的拒绝反馈。旧 JSON 未保存完整模型帧，能确认拒绝路径与后续成功，不能确认模型实际收到的信息全集。三臂末态 eligible 均为真，旧请求因 Full 专属的 run token 过期而受限，物理提交时的共同授权条件无法验证。目标物理 resource/sink version 及 expected_sink_version 未记录；表中的 sink epoch 仅为导出的 SQLite 对象末态。编码并发编辑改的是 `spec.txt`，没有对 `bug.py` 注入并发写或目标 CAS。

40 格保留为历史 Full Only。它们支持对各自执行路径的描述，公平归因均为 INCONCLUSIVE。Both Correct 中的 stale_credential 以及 Both Wrong 中的 permission_revoked 也分别有 Full 独享的 supersede 和 revoke，结果一致不能证明实验条件一致。

## 审计文件

| 文件 | 粒度 |
| --- | --- |
| [old_matrix_audit.csv](../audit/old_matrix_audit.csv) | 360 单格，保留评分、来源和 SHA-256 |
| [asymmetric_faults.csv](../audit/asymmetric_faults.csv) | 120 cluster，包括对称的对照场景 |
| [asymmetric_scoring.csv](../audit/asymmetric_scoring.csv) | 360 单格，标注各历史评分分支和证据 |
| [proposal_pairing_audit.csv](../audit/proposal_pairing_audit.csv) | 120 cluster，三臂 ID 与冻结证据 |
| [full_only_success_audit.csv](../audit/full_only_success_audit.csv) | 40 cluster，逐格信息、资格和版本审计 |
| [historical_data_integrity.md](../audit/historical_data_integrity.md) | 历史数据来源、哈希和独立复核边界 |
