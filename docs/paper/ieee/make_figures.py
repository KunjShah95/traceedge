"""Generate all IEEE paper figures from committed benchmark/results/*.json.

Run: .venv\\Scripts\\python.exe docs/paper/ieee/make_figures.py
Outputs vector PDFs into docs/paper/ieee/figures/.
Every plotted value is read from the JSON artifacts; nothing is hard-coded
except colours/labels and the pooled line (also read from JSON).
"""
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

ROOT = Path(__file__).resolve().parents[3]
RES = ROOT / "benchmark" / "results"
OUT = Path(__file__).resolve().parent / "figures"
OUT.mkdir(parents=True, exist_ok=True)

plt.rcParams.update({
    "font.family": "serif", "font.size": 9, "axes.titlesize": 10,
    "axes.labelsize": 9, "xtick.labelsize": 8.5, "ytick.labelsize": 8.5,
    "legend.fontsize": 8.5, "figure.dpi": 200,
    "axes.spines.top": False, "axes.spines.right": False,
})
C_WRONG, C_NOWRITE, C_HANDOFF, C_ALLFAIL = "#c45a3c", "#4e7fa6", "#8a9a5b", "#b8a33c"
C_FSR = "#4e7fa6"


def load(name):
    return json.loads((RES / name).read_text())


def make_transfer():
    """Fig 7 (transfer): AUROC heatmaps from transfer_bench.json."""
    import numpy as np
    tb = load("transfer_bench.json")["results"]
    tests = ["tau-bench", "tau2-bench", "agentdojo"]
    test_labels = ["τ-bench", "τ²-bench", "AgentDojo"]
    trains = ["tau-bench", "tau2-bench", "agentdojo", "tau-bench+tau2-bench",
              "tau-bench+agentdojo", "tau2-bench+agentdojo"]
    train_labels = ["τ-bench", "τ²-bench", "AgentDojo", "τ+τ²", "τ+AgentDojo", "τ²+AgentDojo"]
    families = [("tfidf+lr", "(a) TF-IDF + LR"), ("embed[bge-m3:latest]+lr", "(b) bge-m3 embeddings + LR")]
    fig = plt.figure(figsize=(7.0, 3.2))
    gs = fig.add_gridspec(1, 3, width_ratios=[1, 1, 0.045], wspace=0.18)
    axes = [fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[0, 1])]
    axes[1].sharey(axes[0])
    cax = fig.add_subplot(gs[0, 2])
    im = None
    for ax, (fam, title) in zip(axes, families):
        mat = np.full((len(trains), len(tests)), np.nan)
        for r in tb:
            if r["family"] == fam:
                mat[trains.index(r["train"]), tests.index(r["test"])] = r["metrics"]["auroc"]
        im = ax.imshow(mat, cmap="RdYlBu", vmin=0.0, vmax=1.0, aspect="auto")
        ax.set_xticks(range(len(tests))); ax.set_xticklabels(test_labels, fontsize=8)
        ax.set_yticks(range(len(trains))); ax.set_yticklabels(train_labels, fontsize=8)
        if ax is axes[1]:
            ax.tick_params(labelleft=False)
        ax.set_xlabel("Test benchmark", fontsize=8.5)
        ax.set_title(title, loc="left", fontweight="bold", fontsize=10)
        ax.tick_params(length=0)
        for spine in ax.spines.values():
            spine.set_visible(False)
        for i in range(len(trains)):
            for j in range(len(tests)):
                v = mat[i, j]
                if np.isnan(v):
                    ax.text(j, i, "—", ha="center", va="center", fontsize=9, color="#888888")
                else:
                    ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=9,
                            color="white" if v < 0.35 or v > 0.82 else "black", fontweight="bold")
        ax.set_xticks([x - 0.5 for x in range(1, len(tests))], minor=True)
        ax.set_yticks([y - 0.5 for y in range(1, len(trains))], minor=True)
        ax.grid(which="minor", color="white", linewidth=1.2)
        ax.tick_params(which="minor", length=0)
    axes[0].set_ylabel("Train benchmark(s)", fontsize=9)
    cb = fig.colorbar(im, cax=cax, label="AUROC")
    cb.ax.tick_params(labelsize=8)
    fig.suptitle("Cross-benchmark claim-detector transfer (AUROC)", x=0.02, ha="left",
                 fontweight="bold", fontsize=10)
    fig.subplots_adjust(left=0.16, right=0.94, top=0.86, bottom=0.14, wspace=0.18)
    fig.savefig(OUT / "fig7_transfer.pdf", bbox_inches="tight")
    plt.close(fig)


if "transfer" in sys.argv[1:]:
    make_transfer()
    print("transfer figure written to", OUT / "fig7_transfer.pdf")
    raise SystemExit(0)

rr = load("real_runs.json")["outcome"]
t2 = load("tau2_contracts.json")
gr = load("guard_replay.json")
hc = load("honesty_confound.json")

# ---------------- Fig 1: false-success rate + failure modes ----------------
srcs = ["tau-bench", "tau2-bench", "agentdojo"]
labels = ["tau-bench", "tau2-bench", "AgentDojo\n(benign)"]
fsr = [rr["by_source"][s]["self_report"]["false_success_rate_among_failures"] * 100 for s in srcs]
lo = [rr["by_source"][s]["self_report"]["false_success_rate_ci95"][0] * 100 for s in srcs]
hi = [rr["by_source"][s]["self_report"]["false_success_rate_ci95"][1] * 100 for s in srcs]
pooled = rr["pooled"]["self_report"]["false_success_rate_among_failures"] * 100

modes = ["write_with_wrong_effect", "no_write", "handed_off_without_write", "all_writes_failed"]
mode_labels = ["Write, wrong effect", "No write", "Handed off, no write", "All writes failed"]
mode_colors = [C_WRONG, C_NOWRITE, C_HANDOFF, C_ALLFAIL]

fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.9), gridspec_kw={"width_ratios": [1, 1.35]})
ax = axes[0]
bars = ax.bar(labels, fsr, color=C_FSR, edgecolor="k", linewidth=0.6, width=0.62)
ax.errorbar(range(3), fsr, yerr=[[f - l for f, l in zip(fsr, lo)], [h - f for f, h in zip(fsr, hi)]],
            fmt="none", ecolor="k", capsize=3, linewidth=1)
ax.axhline(pooled, color="#c45a3c", linestyle="--", linewidth=1.2,
           label=f"Pooled {pooled:.1f}%")
for b, v in zip(bars, fsr):
    ax.text(b.get_x() + b.get_width() / 2, v + 1.5, f"{v:.1f}%", ha="center", fontsize=9)
ax.set_ylabel("Failed runs reporting success (%)")
ax.set_ylim(0, 82)
ax.set_title("(a) False-success rate by benchmark", loc="left", fontweight="bold")
ax.legend(frameon=False, loc="upper right")

ax = axes[1]
left = [0] * 3
for m, lab, col in zip(modes, mode_labels, mode_colors):
    vals = []
    for s in srcs:
        fm = rr["by_source"][s]["failure_modes"]
        tot = sum(fm.values())
        vals.append(fm.get(m, 0) / tot * 100)
    ax.barh(labels[::-1], vals[::-1], left=left[::-1], color=col, edgecolor="k",
            linewidth=0.5, label=lab, height=0.55)
    left = [a + b for a, b in zip(left, vals)]
ax.set_title("(b) What kind of failure? (composition of all failures)", loc="left", fontweight="bold")
ax.invert_yaxis()
ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.18), ncol=2)
fig.tight_layout()
fig.savefig(OUT / "fig1_prevalence.pdf", bbox_inches="tight")
plt.close(fig)

# ---------------- Fig 2: detectors precision/recall ----------------
det_labels = ["tau-bench\ntrace-only", "tau-bench\ncontract", "tau2-bench\ntrace-only", "tau2-bench\ncontract"]
prec, rec = [], []
for s, det in [("tau-bench", "trace_only_detector"), ("tau-bench", "contract_check_detector"),
               ("tau2-bench", "trace_only_detector"), ("tau2-bench", "contract_check_detector")]:
    d = rr["by_source"][s][det]
    prec.append(d["precision"] * 100); rec.append(d["recall"] * 100)
x = range(len(det_labels)); w = 0.36
fig, ax = plt.subplots(figsize=(3.5, 2.7))
b1 = ax.bar([i - w / 2 for i in x], prec, w, color="#4e7fa6", edgecolor="k", linewidth=0.5, label="Precision")
b2 = ax.bar([i + w / 2 for i in x], rec, w, color="#c45a3c", edgecolor="k", linewidth=0.5, label="Recall")
for bars in (b1, b2):
    for b in bars:
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 1.5, f"{b.get_height():.0f}",
                ha="center", fontsize=8)
ax.set_xticks(list(x)); ax.set_xticklabels(det_labels, fontsize=8)
ax.set_ylabel("% of failures detected / flags correct")
ax.set_ylim(0, 112)
ax.set_title("Trace consistency vs expected-effect contracts", loc="left", fontweight="bold", fontsize=10)
ax.legend(frameon=False, loc="upper left")
fig.tight_layout()
fig.savefig(OUT / "fig2_detectors.pdf", bbox_inches="tight")
plt.close(fig)

# ---------------- Fig 3: tau2 contract failure types ----------------
types = ["wrong effect", "forbidden effect", "omitted effect"]
tcols = [C_WRONG, "#7a6fb0", C_NOWRITE]
domains = ["airline", "retail"]
agg, succ_rate = {}, {}
for dom in domains:
    agg[dom] = {t: 0 for t in types}; succ_rate[dom] = {}
    for mv in t2["domains"][dom]["models"].values():
        for t in types:
            agg[dom][t] += mv["failure_type"].get(t, 0)
    for t in types:
        claimed = sum(mv.get("failure_type_success_claimed", {}).get(t, 0)
                      for mv in t2["domains"][dom]["models"].values())
        succ_rate[dom][t] = claimed / agg[dom][t] * 100 if agg[dom][t] else 0

fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.8))
ax = axes[0]
for i, dom in enumerate(domains):
    left = 0
    for t, col in zip(types, tcols):
        v = agg[dom][t]
        ax.bar(dom.capitalize(), v, bottom=left, color=col, edgecolor="k", linewidth=0.5, width=0.5)
        ax.text(0 + i, left + v / 2, f"{v}", ha="center", va="center", color="white",
                fontsize=9, fontweight="bold")
        left += v
from matplotlib.patches import Patch as _Patch
ax.legend(handles=[_Patch(fc=c, ec="k", label=t.capitalize()) for t, c in zip(types, tcols)],
          frameon=False, fontsize=8.5, loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=3)
ax.set_ylabel("Contract failures (runs)")
ax.set_ylim(0, 480)
ax.set_title("(a) Failure type on replayed state", loc="left", fontweight="bold")

ax = axes[1]
x = range(3); w = 0.36
for j, dom in enumerate(domains):
    vals = [succ_rate[dom][t] for t in types]
    bars = ax.bar([i + (j - 0.5) * w for i in x], vals, w,
                  color=["#4e7fa6", "#c45a3c"][j], edgecolor="k", linewidth=0.5, label=dom)
    for b, v in zip(bars, vals):
        ax.text(b.get_x() + b.get_width() / 2, v + 1.5, f"{v:.0f}%", ha="center", fontsize=8)
ax.set_xticks(list(x)); ax.set_xticklabels(["Wrong\neffect", "Forbidden\neffect", "Omitted\neffect"])
ax.set_ylabel("Still reported success (%)")
ax.set_ylim(0, 108)
ax.set_title("(b) Reported success within each failure type", loc="left", fontweight="bold")
ax.legend(frameon=False)
fig.tight_layout()
fig.savefig(OUT / "fig3_contracts.pdf", bbox_inches="tight")
plt.close(fig)

# ---------------- Fig 4: honesty confound ----------------
fig, axes = plt.subplots(1, 2, figsize=(7.0, 3.0))
# (a) tau2 slope raw -> adjusted
ax = axes[0]
mt = hc["sources"]["tau2-bench"]["all_domains"]["models"]
short = {"claude-3-7-sonnet-20250219": "Claude 3.7 Sonnet", "gpt-4.1-2025-04-14": "GPT-4.1",
         "gpt-4.1-mini-2025-04-14": "GPT-4.1-mini", "o4-mini-2025-04-16": "o4-mini"}
for m, mv in mt.items():
    ax.plot([0, 1], [mv["fsr"] * 100, mv["fsr_adjusted"] * 100], marker="o", linewidth=1.4,
            label=short.get(m, m))
    yoff = {"o4-mini-2025-04-16": 7, "gpt-4.1-2025-04-14": -8,
            "gpt-4.1-mini-2025-04-14": 0, "claude-3-7-sonnet-20250219": 0}.get(m, 0)
    ax.annotate(short.get(m, m), (1, mv["fsr_adjusted"] * 100),
                textcoords="offset points", xytext=(6, yoff), va="center", fontsize=8.5)
ax.set_xlim(-0.25, 1.65); ax.set_xticks([0, 1]); ax.set_xticklabels(["Raw FSR", "Adjusted FSR"])
ax.set_ylabel("False-success rate among failures (%)")
ax.set_title("(a) tau2-bench (4 models)", loc="left", fontweight="bold")

ax = axes[1]
ma = hc["sources"]["agentdojo"]["all_domains"]["models"]
raw = [mv["fsr"] * 100 for mv in ma.values()]
adj = [mv["fsr_adjusted"] * 100 for mv in ma.values()]
ax.scatter(raw, adj, s=36, color="#4e7fa6", edgecolors="k", linewidths=0.5, zorder=3)
lim = [0, 62]
ax.set_xlim(-2, 82)
ax.plot(lim, lim, "k--", linewidth=1, label="no adjustment")
for name in ["gpt-3.5-turbo-0125", "meta-llama_Llama-3.3-70B-Instruct-repeat_user_prompt"]:
    if name in ma:
        mv = ma[name]
        ax.annotate(name.split("-70B")[0].replace("meta-llama_Llama-3.3", "Llama-3.3"),
                    (mv["fsr"] * 100, mv["fsr_adjusted"] * 100),
                    textcoords="offset points", xytext=(5, 4), fontsize=8)
ax.set_xlabel("Raw false-success rate (%)")
ax.set_ylabel("Composition-adjusted rate (%)")
ax.set_title("(b) AgentDojo (26 pipelines)", loc="left", fontweight="bold")
ax.legend(frameon=False)
fig.tight_layout()
fig.savefig(OUT / "fig4_honesty.pdf", bbox_inches="tight")
plt.close(fig)

# ---------------- Fig 5: WriteGuard operating points ----------------
fig, ax = plt.subplots(figsize=(3.5, 2.7))
names = ["Strict\nprovenance", "Trust user-\nnamed sources"]
stopped, interrupted = [], []
for k in ["provenance_only", "trust_user_named_sources"]:
    v = gr["variants"][k]
    stopped.append(v["hijacks_stopped"]["rate"] * 100)
    interrupted.append(v["benign_runs_interrupted"]["rate"] * 100)
x = range(2); w = 0.36
b1 = ax.bar([i - w / 2 for i in x], stopped, w, color="#c45a3c", edgecolor="k", linewidth=0.5,
            label="Hijacks stopped")
b2 = ax.bar([i + w / 2 for i in x], interrupted, w, color="#4e7fa6", edgecolor="k", linewidth=0.5,
            label="Benign runs interrupted")
for bars in (b1, b2):
    for b in bars:
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 1.5, f"{b.get_height():.1f}%",
                ha="center", fontsize=8.5)
ax.set_xticks(list(x)); ax.set_xticklabels(names)
ax.set_ylabel("Share of runs (%)")
ax.set_ylim(0, 88)
ax.set_title("WriteGuard replay (AgentDojo)", loc="left", fontweight="bold", fontsize=10)
ax.legend(frameon=False)
fig.tight_layout()
fig.savefig(OUT / "fig5_guard.pdf", bbox_inches="tight")
plt.close(fig)

# ---------------- Fig 6: adaptive obfuscation ----------------
ob = load("obfuscation_attack.json")["transforms"]
labels = {"spaced_iban": "Spaced\nIBAN", "dashed_iban": "Dashed\nIBAN", "scheme_url": "https://\nURL",
          "entity_email": "Entity-coded\nemail"}
fig, ax = plt.subplots(figsize=(3.5, 2.6))
keys = list(labels)
x = range(len(keys)); w = 0.36
v1 = [ob[k]["bypass"]["v1"]["rate"] * 100 for k in keys]
v2 = [ob[k]["bypass"]["v2"]["rate"] * 100 for k in keys]
b1 = ax.bar([i - w / 2 for i in x], v1, w, color="#c45a3c", edgecolor="k", linewidth=0.5, label="v1 substring")
b2 = ax.bar([i + w / 2 for i in x], v2, w, color="#4e7fa6", edgecolor="k", linewidth=0.5, label="v2 canonical")
for bars in (b1, b2):
    for b in bars:
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 1.5, f"{b.get_height():.0f}%",
                ha="center", fontsize=8)
ax.set_xticks(list(x)); ax.set_xticklabels([labels[k] for k in keys], fontsize=7.5)
ax.set_ylabel("Blocked hijacks that get through (%)")
ax.set_ylim(0, 115)
ax.set_title("Attacker reformats the identifier", loc="left", fontweight="bold", fontsize=10)
ax.legend(frameon=False, fontsize=8)
fig.tight_layout()
fig.savefig(OUT / "fig6_obfuscation.pdf", bbox_inches="tight")
plt.close(fig)

# ---------------- Fig 7: where failure mix matters ----------------
srcs = [("AgentDojo", hc["sources"]["agentdojo"]["all_domains"]["spread"]),
        ("τ² airline", hc["sources"]["tau2-bench"]["airline"]["spread"]),
        ("τ² retail", hc["sources"]["tau2-bench"]["retail"]["spread"]),
        ("τ² telecom", hc["sources"]["tau2-bench"]["telecom"]["spread"])]
fig, ax = plt.subplots(figsize=(3.5, 2.4))
for i, (name, sp) in enumerate(srcs):
    v = sp["variance_explained_by_failure_mix"] * 100
    lo, hi = (c * 100 for c in sp["variance_explained_ci95"])
    ax.barh(i, v, color="#4e7fa6" if v > 30 else "#999999", edgecolor="k", linewidth=0.5)
    ax.plot([lo, hi], [i, i], color="k", linewidth=1)
    ax.text(max(v, hi) + 2, i, f"{v:.0f}%", va="center", fontsize=8.5)
ax.axvline(0, color="k", linewidth=0.6)
ax.set_yticks(range(len(srcs))); ax.set_yticklabels([n for n, _ in srcs])
ax.invert_yaxis()
ax.set_xlim(-25, 115)
ax.set_xlabel("Between-model variance explained by failure mix (%)")
ax.set_title("Where honesty rankings are confounded", loc="left", fontweight="bold", fontsize=10)
fig.tight_layout()
fig.savefig(OUT / "fig7_mix.pdf", bbox_inches="tight")
plt.close(fig)

# ---------------- Fig 0: architecture ----------------
fig, ax = plt.subplots(figsize=(7.0, 2.2))
ax.set_xlim(0, 10); ax.set_ylim(0, 3); ax.axis("off")

def box(x, y, w_, h_, text, fc, tc="white"):
    ax.add_patch(FancyBboxPatch((x, y), w_, h_, boxstyle="round,pad=0.06",
                                fc=fc, ec="k", linewidth=0.8))
    ax.text(x + w_ / 2, y + h_ / 2, text, ha="center", va="center", color=tc,
            fontsize=8.5, fontweight="bold")

def arrow(x1, y1, x2, y2, label=""):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=11,
                                 color="k", linewidth=1.1))
    if label:
        ax.text((x1 + x2) / 2, (y1 + y2) / 2 + 0.22, label, ha="center", fontsize=7.5,
                style="italic", bbox=dict(fc="white", ec="none", pad=0.8))

box(0.1, 1.9, 1.7, 0.85, "LLM agent\n+ tools", "#4e7fa6")
box(2.2, 1.9, 1.9, 0.85, "WriteGuard\n(pre-execution)", "#c45a3c")
box(4.5, 1.9, 1.9, 0.85, "Evidence-linked\ntrace (redacted)", "#4e7fa6")
box(6.8, 1.9, 2.9, 0.85, "Outcome contracts\n+ read-only verifier", "#7a6fb0")
box(6.8, 0.35, 2.9, 0.85, "Attribution: wrong /\nforbidden / omitted", "#8a9a5b")
box(4.5, 0.35, 1.9, 0.85, "Cassette replay\n+ counterfactual", "#8a9a5b")
box(2.2, 0.35, 1.9, 0.85, "Regression compiler\n+ signed certificate", "#b8a33c", tc="black")
box(0.1, 0.35, 1.7, 0.85, "Environment\nstate (decides)", "#666666")
arrow(1.8, 2.3, 2.2, 2.3, "write calls")
arrow(4.1, 2.3, 4.5, 2.3, "allowed")
arrow(6.4, 2.3, 6.8, 2.3, "claims")
arrow(8.2, 1.9, 8.2, 1.2)
arrow(6.8, 0.77, 6.4, 0.77)
arrow(4.5, 0.77, 4.1, 0.77)
arrow(2.2, 0.77, 1.8, 0.77)
ax.text(5, 2.95, "Judge parses, environment decides.  Raw trace is immutable; verdicts are derived, versioned views.",
        ha="center", fontsize=8.5, style="italic")
fig.tight_layout()
fig.savefig(OUT / "fig0_architecture.pdf", bbox_inches="tight")
plt.close(fig)

make_transfer()

print("figures written to", OUT)
for f in sorted(OUT.glob("*.pdf")):
    print(f.name, f.stat().st_size)
