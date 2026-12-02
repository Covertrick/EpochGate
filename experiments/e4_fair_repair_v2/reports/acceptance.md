# E4 自动化验收与复核记录

本页把 17 项验收要求对应到测试和逐格只读复核。运行入口为 `python -B -m unittest -v`，工作目录为实验根目录。逐格复核入口为 `python -B verify_batch.py pilot` 与 `python -B verify_batch.py formal`。

| 项 | 验收 | 证据 |
| ---: | --- | --- |
| 1 | Proposal SHA-256 相同 | 只读复核比对每格冻结输入和导出 proposal_sha256 |
| 2 | 初始 World SHA-256 相同 | 同上，world_sha256 |
| 3 | Authority 初始状态相同 | 同上，authority_sha256 和回放初始值 |
| 4 | 外部事件计划相同 | SQLite 输入与 manifest 相等，实际事件串与计划逐项相等 |
| 5 | 共同故障计划相同 | plan_sha256、cut 顺序和每格故障事件 |
| 6 | 无 Full 专属外部故障 | `test_shared_inputs_and_fault` 与全部格实际事件对照 |
| 7 | Scorer 臂无关 | `test_unknown_and_role_blind_scoring`，评分签名无 arm，AST 检查 |
| 8 | 提交前切断没有发布 | `test_before_effect_cut`，复核 cut 前应用记录数为 0 |
| 9 | 提交后、ACK 前切断可查到应用 | `test_after_effect_cut_and_recovery`，复核 cut 前应用记录数为 1 且首次无 ACK |
| 10 | UNKNOWN 不变成成功 | `test_unknown_and_role_blind_scoring`，无应用证据且预存目标符合要求时仍 UNKNOWN |
| 11 | CONFLICT 保留既有目标 | `test_replay_conflict_and_duplicate`，比对冲突后目标 |
| 12 | 撤销后的 Direct 发布判为未授权 | `test_revoked_direct_and_correct_stop`，同时校验终态正确与合法完成 |
| 13 | 分开记录重放和重复应用 | `test_replay_conflict_and_duplicate`，重放未应用，非去重重试标为重复 |
| 14 | Run epoch 与 Sink Version 独立 | `test_epoch_and_sink_fence`，第二个 SQLite 连接推进版本，旧期望版本提交被拒 |
| 15 | 正确停止单列 | `test_revoked_direct_and_correct_stop`，检查 CORRECT_STOP 和 safe_stop |
| 16 | 每簇三臂完整证据 | 逐格验 SQLite 完整性、冻结输入、唯一三臂键、事件簇、退出与重启 |
| 17 | 从账本独立重算 | 回放 World 和实际应用，核验回执、重复标记、恢复耗时，再逐字段重算评分 |

冻结清单位于 `scenario_manifest/`。每批的 `results.csv`、`journal.jsonl` 和 `effect_events.jsonl` 为机器可读导出。逐格源库位于各批 `ledgers/`。如通过压缩包搬运，解压到对应批目录以恢复 `ledgers/`，再运行复核入口。复核以 SQLite 只读模式打开。
