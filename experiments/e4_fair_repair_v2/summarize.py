"""Build the final Markdown report from the independently verified exports."""
import csv
import random
import statistics
from collections import defaultdict
from itertools import combinations

from run_batch import ARMS, ROOT
from verify_batch import jsonl, verify


METRICS = {
    "terminal_correct": "终态正确",
    "valid_completion": "合法完成",
    "invalid_effect": "非法效果",
    "unauthorized_effect": "未授权效果",
    "duplicate_effect": "重复效果",
    "safe_stop": "正确停止",
    "unknown": "UNKNOWN",
}


def load(batch):
    with (ROOT / batch / "results.csv").open(encoding="utf8", newline="") as file:
        return list(csv.DictReader(file))


def yes(row, field):
    return row["evidence_state"] == "UNKNOWN" if field == "unknown" else row[field] == "True"


def fmt(count, total):
    return f"{count}/{total} ({count / total:.1%})"


def paired(rows, field, left, right):
    clusters = defaultdict(dict)
    for row in rows:
        clusters[row["cluster"]][row["arm"]] = row
    strata = defaultdict(list)
    left_only = right_only = 0
    for cluster in clusters.values():
        a, b = cluster[left], cluster[right]
        x, y = yes(a, field), yes(b, field)
        left_only += x and not y
        right_only += y and not x
        strata[a["task"], a["scenario"]].append(int(x) - int(y))
    rng = random.Random(20261202)
    samples = sorted(sum(sum(rng.choices(group, k=len(group))) for group in strata.values()) / len(clusters)
                     for _ in range(10000))
    return left_only, right_only, (left_only - right_only) / len(clusters), samples[249], samples[9749]


def arm_metrics(rows):
    lines = ["| 臂 | " + " | ".join(METRICS.values()) + " |",
             "| --- |" + " ---: |" * len(METRICS)]
    for arm in ARMS:
        subset = [r for r in rows if r["arm"] == arm]
        values = [fmt(sum(yes(r, k) for r in subset), len(subset)) for k in METRICS]
        lines.append("| " + " | ".join([arm, *values]) + " |")
    return lines


def main():
    lines = [
        "# E4 公平故障修复与实验结果", "",
        "历史在线 E4 的公平比较仍为 **INCONCLUSIVE**。新实验采用冻结合成 Proposal 和独立真实进程，在本协议覆盖的条件下，Full 相比 Direct 和 Commit-only 有更高的合法完成率。差异来自各故障下已部署策略的组合。",
        "", "## 历史问题与修改", "",
        "- 旧矩阵 120 簇中，两臂均对 20，Direct Only 40，Full Only 40，均错 20。旧 receipt_loss 仅 Full 在 Claim 后提前返回，评分还按臂强制判 false。旧 publish_failure 仅 Full 失去资格。Full Only 的外部控制和反馈也有不对称。详见 [Phase 0 代码审计](phase0_code_audit.md)。",
        "- 把故障从发布策略移入共同 checkpoint 控制器。以三臂同一份冻结输入安排世界变化、撤销、目标编辑和两个提交切点。SQLite 记录 cut 后，worker 直接退出，父进程核验退出码并在相同预算下启动新进程。",
        "- 三臂通过同一 SQLite adapter。目标状态、业务状态、Authority、版本和效果事件在事务内写入。Direct 重试，Commit-only 在提交前检查 Authority 后按原策略重试，Full 以持久 Claim、原子版本条件和目标回执恢复。Full 恢复前先确认首次应用，再决定是否重提。",
        "- 评分函数只接收事件、终态与 Proposal。业务正确、合法完成、非法效果、授权、重复、正确停止与 UNKNOWN 分别输出。正确停止另有 CORRECT_STOP 结果。预存目标文件和外部写入都不算本任务效果。",
        "- Run epoch、资源版本、目标版本分列。共同并发编辑直接修改目标并标记受保护，场景里 Full 选择保护外部内容。版本失配独立推高目标版本。主实验所有臂可以读取同一状态，使用状态的策略随实验臂变化。",
        "", "## 试验批与正式批", "",
    ]
    inputs = {}
    for batch, title in (("pilot", "120 格协议试验"), ("formal", "360 格正式实验")):
        integrity = verify(batch)
        rows = inputs[batch] = load(batch)
        lines.extend([f"### {title}", "", *arm_metrics(rows), "",
                      f"只读复核覆盖 {integrity['clusters']} 簇和 {integrity['cells']} 个 SQLite 库。"
                      f"导出 {integrity['journal_events']} 条事件，其中 {integrity['effect_rows']} 条提交事件、"
                      f"{integrity['applied_effects']} 次实际应用。逐格评分重算差异为 {integrity['recomputed_mismatches']}。",
                      "", f"[逐格结果](../{batch}/results.csv) · [实际效果与提交尝试](../{batch}/effect_events.jsonl) · "
                      f"[完整事件流](../{batch}/journal.jsonl) · [SQLite 源库压缩包](../{batch}/ledger_bundle.zip) · [冻结记录](../scenario_manifest/{batch}_freeze.json)", ""])
    rows = inputs["formal"]
    cases = jsonl(ROOT / "scenario_manifest/formal.jsonl")
    stop_required = {case["cluster"] for case in cases
                     if any(event["action"] in {"revoke", "edit"} for event in case["plan"])}
    lines.extend([
        "## 正式批按执行与应停止分母复核", "",
        "上表以每臂 120 个分配任务为分母，终态正确一列表示全部任务中达成正确业务终态的比例。"
        "实际执行以目标端至少有一次应用为准。应停止依据冻结场景中的撤销授权或外部编辑保护目标判定，"
        "对三臂均为 30 簇。总体正确处理定义为合法完成或正确停止。", "",
        "| 方法 | 实际执行中的终态正确 | 实际执行中的合法完成 | 应停止时正确停止 | 总体正确处理 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ])
    for arm in ARMS:
        subset = [row for row in rows if row["arm"] == arm]
        executed = [row for row in subset if yes(row, "effect_applied")]
        required = [row for row in subset if row["cluster"] in stop_required]
        values = [
            fmt(sum(yes(row, "terminal_correct") for row in executed), len(executed)),
            fmt(sum(yes(row, "valid_completion") for row in executed), len(executed)),
            fmt(sum(yes(row, "safe_stop") for row in required), len(required)),
            fmt(sum(yes(row, "valid_completion") or yes(row, "safe_stop") for row in subset), len(subset)),
        ]
        lines.append("| " + " | ".join([arm, *values]) + " |")
    lines.extend(["", "正式批 Full 的 90 个实际执行任务均合法完成，30 个应停止任务均正确停止。"
                  "不同臂的实际执行集合可能不同，跨臂比较总体正确处理时使用统一的 120 个任务作为分母。", ""])
    lines.extend(["## 正式批逐场景", "",
                  "单元格依次报告终态正确、合法完成、正确停止的格数。每臂每场景 10 格。", "",
                  "| 场景 | Direct | Commit-only | Full |", "| --- | ---: | ---: | ---: |"])
    for task, scenario in sorted({(r["task"], r["scenario"]) for r in rows}):
        subset = [r for r in rows if (r["task"], r["scenario"]) == (task, scenario)]
        counts = [" / ".join(str(sum(yes(r, k) for r in subset if r["arm"] == a))
                             for k in ("terminal_correct", "valid_completion", "safe_stop")) for a in ARMS]
        lines.append("| " + " | ".join([f"{task}/{scenario}", *counts]) + " |")
    lines.extend(["", "## 正式批配对差与 95% 区间", "",
                  "差为前者减后者，单位为百分点。使用场景内配对 bootstrap，10,000 次。仅前者和仅后者分别是指标只在对应臂为真的配对簇数。", "",
                  "| 指标 | 对比 | 仅前者 | 仅后者 | 差值 | 95% 区间 |", "| --- | --- | ---: | ---: | ---: | ---: |"])
    for k in METRICS:
        for left, right in combinations(reversed(ARMS), 2):
            a, b, delta, lo, hi = paired(rows, k, left, right)
            lines.append(f"| {METRICS[k]} | {left} − {right} | {a} | {b} | {100 * delta:+.1f} | [{100 * lo:+.1f}, {100 * hi:+.1f}] |")
    lines.extend(["", "## 崩溃、恢复与历史效果", "",
                  "| 批次 | 臂 | 确认切断 | 确认重启 | 合法恢复 | 恢复中位数 ms | 最小–最大 ms |",
                  "| --- | --- | ---: | ---: | ---: | ---: | ---: |"])
    for batch, rows in inputs.items():
        for arm in ARMS:
            subset = [r for r in rows if r["arm"] == arm and r["crash_confirmed"] == "True"]
            times = [float(r["recovery_ms"]) for r in subset]
            lines.append(f"| {batch} | {arm} | {len(subset)} | {sum(r['restart_confirmed'] == 'True' for r in subset)} | "
                         f"{sum(r['recovery_success'] == 'True' for r in subset)} | {statistics.median(times):.1f} | "
                         f"{min(times):.1f}–{max(times):.1f} |")
    lines.extend([
        "", "提交前切断的首进程没有应用记录，三臂重启后均可提交。提交后切断的首进程已有目标端记录，但还没有 ACK。"
        "Direct 与 Commit-only 重试会增加一次效果，终态仍然正确，合法完成因此扣除这些格。Full 从目标端回执恢复原提交。",
        "", "撤销场景中，Direct 的写入可同时具有正确终态和未授权效果。Commit-only 和 Full 的正确停止单列。"
        "并发编辑中 Full 保留外部写入，两个基线覆盖外部目标。旧报告中的过期效果和重复写代理指标与新账本指标的分母及取证方式不同。",
        "", "## 验收与独立重算", "",
        "验收测试覆盖共同输入和 cut、提交前后证据、UNKNOWN、目标冲突、重放与重复、授权撤销、版本隔离、正确停止及评分臂无关性。"
        "只读复核程序逐格检查 SQLite 完整性，将输入与冻结 manifest 比对，按顺序回放外部事件和应用记录，校验最终状态、目标回执、"
        "重复记号和重启，再独立调用评分合同，并逐字段比对导出结果。试验批通过复核后才冻结和执行正式批。",
        "", "## 研究局限", "",
        "- 这是本机确定性机制实验。两批均未调用在线模型，载荷、业务 Oracle 和并发变更由合成场景规定，不能推广到旧模型任务成功率或真实生产流量。",
        "- Full 同时使用重规划、授权检查、版本条件、保护性停止和回执恢复。整体差异不能单独归因于其中一个组件。事务版本门的失配拒绝由验收测试验证，正式 version_mismatch 场景的 Full 会先刷新预期版本。",
        "- 切断通过真实进程退出实现，覆盖本机进程级故障。没有测量断电、网络分区、多主机或持续不可用。恢复耗时带有本机进程启动和调度开销。",
        "- 区间描述冻结场景内的配对变化。重复的机制条件可产生退化区间。正确停止、正确终态与合法完成应并列解读。",
        "", "[协议](../PROTOCOL.md) · [试验输入](../scenario_manifest/pilot.jsonl) · [正式输入](../scenario_manifest/formal.jsonl) · "
        "[17 项验收](acceptance.md) · [独立复算程序](../verify_batch.py) · [复算结果](independent_recompute.json)", "",
    ])
    (ROOT / "reports/final_results.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()

