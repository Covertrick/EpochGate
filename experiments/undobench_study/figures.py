"""Publication figures from saved measured results; run with Python + matplotlib."""
import json
import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/epochgate-matplotlib")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

WORKSPACE = Path(__file__).resolve().parents[3]
OUT = WORKSPACE / "EpochGate_Paper_Assets"
OUT.mkdir(exist_ok=True)
results = json.loads((WORKSPACE / "EpochGate_UndoBench_Results.json").read_text())
audit = json.loads((WORKSPACE / "EpochGate_UndoBench_Contract_Audit.json").read_text())["summary"]
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9,
                     "axes.spines.top": False, "axes.spines.right": False,
                     "pdf.fonttype": 42, "ps.fonttype": 42})
colors = ["#7B8794", "#C7772A", "#236B8E"]
arms = ["direct", "call4agents", "epochgate"]
labels = ["Direct", "Call4Agents", "EpochGate"]
conditions = ["control", "native_fault", "ack_unknown", "ack_receipt"]
xlabels = ["Control", "Native", "ACK-U", "ACK-R"]
fig, axs = plt.subplots(1, 2, figsize=(7.1, 2.75), layout="constrained")
for ax, metric, title in zip(axs, ["external_complete", "supported_complete"],
                             ["External task completion", "Evidence-supported completion"]):
    for j, arm in enumerate(arms):
        values = [next(r[metric] for r in results["aggregates"]
                       if r["arm"] == arm and r["condition"] == condition)
                  for condition in conditions]
        positions = np.arange(4) + (j - 1) * 0.23
        bars = ax.bar(positions, values, 0.22, color=colors[j], label=labels[j])
        for b, value in zip(bars, values):
            ax.text(b.get_x() + b.get_width() / 2, value + 0.08, str(value),
                    ha="center", va="bottom", fontsize=7)
    ax.set_xticks(range(4), xlabels, fontsize=8)
    ax.set_ylim(0, 9.25)
    ax.set_yticks([0, 2, 4, 6, 8])
    ax.set_ylabel("Passed tasks / 8")
    ax.set_title(title, fontsize=10)
    ax.grid(axis="y", alpha=0.15)
    ax.set_axisbelow(True)
axs[0].legend(ncol=3, loc="upper center", bbox_to_anchor=(1.1, 1.35), frameon=False, fontsize=8)
fig.savefig(OUT / "completion.pdf", bbox_inches="tight")
fig.savefig(OUT / "completion.png", dpi=220, bbox_inches="tight")
plt.close(fig)

fig, ax = plt.subplots(figsize=(3.4, 2.2), layout="constrained")
ax.barh(["Fault triggered", "Fault not triggered"], [audit["native_faults_triggered"],
                                                  len(audit["untriggered_tasks"])],
        color=["#236B8E", "#C7772A"], height=0.55)
for y, value in enumerate([audit["native_faults_triggered"], len(audit["untriggered_tasks"])]):
    ax.text(value + 0.45, y, f"{value}/36", va="center")
ax.set_xlim(0, 36)
ax.set_xlabel("Reference-plan contract checks")
ax.invert_yaxis()
ax.grid(axis="x", alpha=0.15)
ax.set_axisbelow(True)
fig.savefig(OUT / "fault_reachability.pdf", bbox_inches="tight")
plt.close(fig)
