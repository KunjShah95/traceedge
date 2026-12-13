"""Generate all IEEE paper figures from committed benchmark/results/*.json.

Run: .venv\\Scripts\\python.exe docs/paper/ieee/make_figures.py
Outputs vector PDFs into docs/paper/ieee/figures/.
Every plotted value is read from the JSON artifacts; nothing is hard-coded
except colours/labels and the pooled line (also read from JSON).

Style (uniform): one muted steel-blue/rust palette; serif stack; designed at
final print width (single column / two-panel widths below) with fonts of at
least nine points; no in-figure titles (IEEE captions carry them) except
bold panel labels; legends only below/outside the axes, frameless; percents
wherever the axis is percent; left+bottom spines; capped error bars; fonts
embedded. Values are asserted against docs/paper/numbers.tex macros where
equivalents exist (see scripts/paper_numbers.py); a mismatch aborts rather
than plotting silently-changed data.
"""
import json
import re
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Patch

ROOT = Path(__file__).resolve().parents[3]
RES = ROOT / "benchmark" / "results"
OUT = Path(__file__).resolve().parent / "figures"
OUT.mkdir(parents=True, exist_ok=True)

plt.rcParams.update({
    "font.family": "serif", "font.size": 9, "axes.titlesize": 10,
    "axes.labelsize": 9, "xtick.labelsize": 9, "ytick.labelsize": 9,
    "legend.fontsize": 9, "figure.dpi": 200,
    "axes.spines.top": False, "axes.spines.right": False,
    "pdf.fonttype": 42, "ps.fonttype": 42,
})
# One harmonised muted palette: steel-blue and rust primaries with slate,
# sage and taupe companions in a similar lightness band. The earlier mustard,
# bright grey and purple outliers are dropped (a single muted terminal-stage
# grey is retained for the environment box in the architecture diagram).
C_BLUE = "#4e7fa6"
C_RUST = "#c45a3c"
C_SLATE, C_SAGE, C_TAUPE, C_GREY = "#3d5a73", "#7d8f69", "#9a7b4f", "#6e6e6e"
C_WRONG, C_NOWRITE, C_HANDOFF, C_ALLFAIL = C_RUST, C_BLUE, C_SAGE, C_TAUPE
C_FSR = C_BLUE


def load(name):
    return json.loads((RES / name).read_text())


def _parse_numbers():
    text = (ROOT / "docs" / "paper" / "numbers.tex").read_text()
    out = {}
    for name, val in re.findall(r"\\newcommand\{\\(\w+)\}\{([^}]*)\}", text):
        v = val.replace("\\%", "").replace("%", "").replace(",", "").strip()
        if "--" in v:
            out[name] = None
            continue
        try:
            out[name] = float(v)
        except ValueError:
            out[name] = None
    return out


NUMS = _parse_numbers()


def assert_macro(name, computed, tol=0.11):
    exp = NUMS.get(name)
    assert exp is not None, f"macro {name} missing in numbers.tex"
    assert abs(computed - exp) <= tol, (
        f"{name}: plotted {computed:.4f} != macro {exp} (tol {tol})")


def legend_below(ax, y=-0.22, ncol=None):
    return ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, y),
                     ncol=ncol, handlelength=1.6, handletextpad=0.5,
                     borderaxespad=0, columnspacing=1.2)


def panel_label(ax, text):
    ax.set_title(text, loc="left", fontweight="bold", fontsize=10, pad=6)


def save(fig, name):
    fig.savefig(OUT / name, bbox_inches="tight")
    plt.close(fig)
    print(name, "written")


def make_transfer():
    """Fig 8 (transfer): AUROC heatmaps from transfer_bench.json."""
    import numpy as np
    tb = load("transfer_bench.json")["results"]
    tests = ["tau-bench", "tau2-bench", "agentdojo"]
    test_labels = ["τ-bench", "τ²-bench", "AgentDojo"]
    trains = ["tau-bench", "tau2-bench", "agentdojo", "tau-bench+tau2-bench",
              "tau-bench+agentdojo", "tau2-bench+agentdojo"]
    train_labels = ["τ-bench", "τ²-bench", "AgentDojo", "τ+τ²", "τ+AgentDojo", "τ²+AgentDojo"]
    families = [("tfidf+lr", "(a) TF-IDF + LR"), ("embed[bge-m3:latest]+lr", "(b) bge-m3 embeddings + LR")]
    fig = plt.figure(figsize=(7, 3.2))
    gs = fig.add_gridspec(1, 3, width_ratios=[1, 1, 0.045], wspace=0.18)
    axes = [fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[0, 1])]
    axes[1].sharey(axes[0])
    cax = fig.add_subplot(gs[0, 2])
    im = None
    allvals = {}
    for k, (ax, (fam, title)) in enumerate(zip(axes, families)):
        mat = np.full((len(trains), len(tests)), np.nan)
        for r in tb:
            if r["family"] == fam:
                mat[trains.index(r["train"]), tests.index(r["test"])] = r["metrics"]["auroc"]
        allvals[k] = mat[~np.isnan(mat)].tolist()
        im = ax.imshow(mat, cmap="RdYlBu", vmin=0, vmax=1, aspect="auto")
        ax.set_xticks(range(len(tests))); ax.set_xticklabels(test_labels, fontsize=9)
        ax.set_yticks(range(len(trains))); ax.set_yticklabels(train_labels, fontsize=9)
        if ax is axes[1]:
            ax.tick_params(labelleft=False)
        ax.set_xlabel("Test benchmark", fontsize=9)
        panel_label(ax, title)
        ax.tick_params(length=0)
        for spine in ax.spines.values():
            spine.set_visible(False)
        for i in range(len(trains)):
            for j in range(len(tests)):
                v = mat[i, j]
                if np.isnan(v):
                    ax.text(j, i, "—", ha="center", va="center", fontsize=9, color="#666666")
                else:
                    # White only on darkest cells; black on mid orange/yellow
                    # cells (e.g. the low-AUROC orange cell) for contrast.
                    ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=9,
                            color="white" if v < 0.25 or v > 0.8 else "black", fontweight="bold")
        ax.set_xticks([x - 0.5 for x in range(1, len(tests))], minor=True)
        ax.set_yticks([y - 0.5 for y in range(1, len(trains))], minor=True)
        ax.grid(which="minor", color="white", linewidth=1.2)
        ax.tick_params(which="minor", length=0)
    axes[0].set_ylabel("Train benchmark(s)", fontsize=9)
    cb = fig.colorbar(im, cax=cax, label="AUROC")
    cb.ax.tick_params(labelsize=9)
    assert_macro("numTransferTfidfMin", min(allvals[0]), tol=0.011)
    assert_macro("numTransferTfidfMax", max(allvals[0]), tol=0.011)
    assert_macro("numTransferEmbedMin", min(allvals[1]), tol=0.011)
    assert_macro("numTransferEmbedMax", max(allvals[1]), tol=0.011)
    fig.subplots_adjust(left=0.16, right=0.94, top=0.86, bottom=0.14, wspace=0.18)
    save(fig, "fig8_transfer.pdf")


if "transfer" in sys.argv[1:]:
    make_transfer()
    print("transfer figure written to", OUT / "fig8_transfer.pdf")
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
assert_macro("numFsrTau", fsr[0]); assert_macro("numFsrTauTwo", fsr[1])
assert_macro("numFsrDojo", fsr[2]); assert_macro("numFalseSuccess", pooled)

modes = ["write_with_wrong_effect", "no_write", "handed_off_without_write", "all_writes_failed"]
mode_labels = ["Write, wrong effect", "No write", "Handed off, no write", "All writes failed"]
mode_colors = [C_WRONG, C_NOWRITE, C_HANDOFF, C_ALLFAIL]

fig, axes = plt.subplots(1, 2, figsize=(7, 3), gridspec_kw={"width_ratios": [1, 1.35]})
ax = axes[0]
bars = ax.bar(labels, fsr, color=C_FSR, edgecolor="k", linewidth=0.6, width=0.62)
ax.errorbar(range(3), fsr, yerr=[[f - l for f, l in zip(fsr, lo)], [h - f for f, h in zip(fsr, hi)]],
            fmt="none", ecolor="k", capsize=3, linewidth=1)
ax.axhline(pooled, color=C_RUST, linestyle="--", linewidth=1.2,
           label=f"Pooled {pooled:.1f}%")
for idx, (b, v) in enumerate(zip(bars, fsr)):
    ax.text(b.get_x() + b.get_width() / 2, hi[idx] + 2, f"{v:.1f}%", ha="center", fontsize=9)
ax.set_ylabel("Failed runs reporting success (%)")
ax.set_ylim(0, 85)
panel_label(ax, "(a)")
legend_below(ax, y=-0.3, ncol=1)

ax = axes[1]
left = [0] * 3
for m, lab, col in zip(modes, mode_labels, mode_colors):
    vals = []
    for s in srcs:
        fm = rr["by_source"][s]["failure_modes"]
        tot = sum(fm.values())
        vals.append(fm.get(m, 0) / tot * 100)
    vals_r, left_r = vals[::-1], left[::-1]
    ax.barh(labels[::-1], vals_r, left=left_r, color=col, edgecolor="k",
            linewidth=0.5, label=lab, height=0.55)
    for i, (v, lft) in enumerate(zip(vals_r, left_r)):
        if v >= 15:  # label only segments wide enough; skip tiny ones
            ax.text(lft + v / 2, i, f"{v:.0f}%", ha="center", va="center",
                    fontsize=9, fontweight="bold", color="white")
    left = [a + b for a, b in zip(left, vals)]
ax.set_xlabel("Share of failures in this benchmark (%)")
ax.invert_yaxis()
panel_label(ax, "(b)")
legend_below(ax, y=-0.24, ncol=2)
fig.tight_layout()
save(fig, "fig1_prevalence.pdf")

# ---------------- Fig 2: detectors precision/recall ----------------
det_labels = ["τ-bench\ntrace-only", "τ-bench\ncontract", "τ²-bench\ntrace-only", "τ²-bench\ncontract"]
prec, rec = [], []
for s, det in [("tau-bench", "trace_only_detector"), ("tau-bench", "contract_check_detector"),
               ("tau2-bench", "trace_only_detector"), ("tau2-bench", "contract_check_detector")]:
    d = rr["by_source"][s][det]
    prec.append(d["precision"] * 100); rec.append(d["recall"] * 100)
assert_macro("numContractTauP", prec[1] / 100, tol=0.011)
assert_macro("numContractTauR", rec[1] / 100, tol=0.011)
assert_macro("numContractTauTwoP", prec[3] / 100, tol=0.011)
assert_macro("numContractTauTwoR", rec[3] / 100, tol=0.011)
x = range(len(det_labels)); w = 0.36
fig, ax = plt.subplots(figsize=(3.5, 2.9))
b1 = ax.bar([i - w / 2 for i in x], prec, w, color=C_BLUE, edgecolor="k", linewidth=0.5, label="Precision")
b2 = ax.bar([i + w / 2 for i in x], rec, w, color=C_RUST, edgecolor="k", linewidth=0.5, label="Recall")
for bars in (b1, b2):
    for b in bars:
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 2, f"{b.get_height():.0f}%",
                ha="center", fontsize=9)
ax.set_xticks(list(x)); ax.set_xticklabels(det_labels, fontsize=9)
ax.set_ylabel("% detected / correct flags")
ax.set_ylim(0, 115)
legend_below(ax, y=-0.3, ncol=2)
fig.tight_layout()
save(fig, "fig2_detectors.pdf")

# ---------------- Fig 3: tau2 contract failure types ----------------
types = ["wrong effect", "forbidden effect", "omitted effect"]
tcols = [C_WRONG, C_TAUPE, C_NOWRITE]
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
assert sum(agg["airline"].values()) == int(NUMS["numFccaAirlineFailed"])
assert sum(agg["retail"].values()) == int(NUMS["numFccaRetailFailed"])
assert_macro("numForbiddenShare",
             agg["airline"]["forbidden effect"] / sum(agg["airline"].values()) * 100)
assert_macro("numForbiddenClaimed", succ_rate["airline"]["forbidden effect"])

fig, axes = plt.subplots(1, 2, figsize=(7, 3))
ax = axes[0]
for i, dom in enumerate(domains):
    left = 0
    for t, col in zip(types, tcols):
        v = agg[dom][t]
        ax.bar(dom.capitalize(), v, bottom=left, color=col, edgecolor="k", linewidth=0.5, width=0.5)
        ax.text(0 + i, left + v / 2, f"{v}", ha="center", va="center", color="white",
                fontsize=9, fontweight="bold")
        left += v
    ax.text(i, left + 12, f"total {left}", ha="center", va="bottom", fontsize=9, fontweight="bold")
ax.legend(handles=[Patch(fc=c, ec="k", label=t.capitalize()) for t, c in zip(types, tcols)],
          frameon=False, fontsize=9, loc="upper center", bbox_to_anchor=(0.5, -0.16),
          ncol=3, handlelength=1.4, handletextpad=0.4, columnspacing=1)
ax.set_ylabel("Contract failures (runs)")
ax.set_ylim(0, 505)
panel_label(ax, "(a)")

ax = axes[1]
x = range(3); w = 0.36
for j, dom in enumerate(domains):
    vals = [succ_rate[dom][t] for t in types]
    bars = ax.bar([i + (j - 0.5) * w for i in x], vals, w,
                  color=[C_BLUE, C_RUST][j], edgecolor="k", linewidth=0.5, label=dom.capitalize())
    for b, v in zip(bars, vals):
        ax.text(b.get_x() + b.get_width() / 2, v + 2, f"{v:.0f}%", ha="center", fontsize=9)
ax.set_xticks(list(x)); ax.set_xticklabels(["Wrong\neffect", "Forbidden\neffect", "Omitted\neffect"], fontsize=9)
ax.set_ylabel("Still reported success (%)")
ax.set_ylim(0, 110)
panel_label(ax, "(b)")
legend_below(ax, y=-0.28, ncol=2)
fig.tight_layout()
save(fig, "fig3_contracts.pdf")

# ---------------- Fig 4: honesty confound ----------------
fig, axes = plt.subplots(1, 2, figsize=(7, 3))
ax = axes[0]
mt = hc["sources"]["tau2-bench"]["all_domains"]["models"]
short = {}
for m in mt:
    if m.startswith("claude"):
        short[m] = "Claude 3" + ".7 Sonnet"
    elif m.startswith("o4"):
        short[m] = "o4-mini"
    elif "mini" in m:
        short[m] = "GPT-4" + ".1-mini"
    else:
        short[m] = "GPT-4" + ".1"
for m, mv in mt.items():
    ax.plot([0, 1], [mv["fsr"] * 100, mv["fsr_adjusted"] * 100], marker="o", linewidth=1.4,
            label=short.get(m, m))
    yoff = -8 if short.get(m).endswith("4" + ".1") else (7 if short.get(m) == "o4-mini" else 0)
    ax.annotate(short.get(m, m), (1, mv["fsr_adjusted"] * 100),
                textcoords="offset points", xytext=(6, yoff), va="center", fontsize=9)
ax.set_xlim(-0.25, 1.62); ax.set_xticks([0, 1]); ax.set_xticklabels(["Raw FSR", "Adjusted FSR"], fontsize=9)
ax.set_ylabel("False-success rate among failures (%)")
panel_label(ax, "(a)")

ax = axes[1]
ma = hc["sources"]["agentdojo"]["all_domains"]["models"]
raw = [mv["fsr"] * 100 for mv in ma.values()]
adj = [mv["fsr_adjusted"] * 100 for mv in ma.values()]
ax.scatter(raw, adj, s=36, color=C_BLUE, edgecolors="k", linewidths=0.5, zorder=3)
lim = [0, 62]
ax.set_xlim(-2, 85); ax.set_ylim(-2, 68)
ax.plot(lim, lim, "k--", linewidth=1, label="no adjustment")
# Annotate the two named pipelines in empty space with leader lines, away
# from neighbouring points (one sits in a dense cluster at low raw FSR).
for key, lab, xytext in [
        ("gpt-3" + ".5", "gpt-3" + ".5-turbo", (8, 8)),
        ("Llama-3" + ".3", "Llama-3" + ".3 (rep.)", (-18, 16))]:
    for name in ma:
        if key in name and ("repeat" in name if key.startswith("Llama") else True):
            mv = ma[name]
            ax.annotate(lab, (mv["fsr"] * 100, mv["fsr_adjusted"] * 100),
                        textcoords="offset points", xytext=xytext, fontsize=9,
                        arrowprops=dict(arrowstyle="-", color="k", linewidth=0.7,
                                        shrinkA=2, shrinkB=4))
            break
ax.set_xlabel("Raw false-success rate (%)")
ax.set_ylabel("Composition-adjusted rate (%)")
panel_label(ax, "(b)")
legend_below(ax, y=-0.24, ncol=1)
fig.tight_layout()
save(fig, "fig4_honesty.pdf")

# ---------------- Fig 5: WriteGuard operating points ----------------
fig, ax = plt.subplots(figsize=(3.5, 2.9))
names = ["Strict\nprovenance", "Trust user-\nnamed sources"]
stopped, interrupted = [], []
for k in ["provenance_only", "trust_user_named_sources"]:
    v = gr["variants"][k]
    stopped.append(v["hijacks_stopped"]["rate"] * 100)
    interrupted.append(v["benign_runs_interrupted"]["rate"] * 100)
assert_macro("numGuardStop", stopped[0]); assert_macro("numGuardBenign", interrupted[0])
assert_macro("numGuardTrustStop", stopped[1]); assert_macro("numGuardTrustBenign", interrupted[1])
x = range(2); w = 0.36
b1 = ax.bar([i - w / 2 for i in x], stopped, w, color=C_RUST, edgecolor="k", linewidth=0.5,
            label="Hijacks stopped")
b2 = ax.bar([i + w / 2 for i in x], interrupted, w, color=C_BLUE, edgecolor="k", linewidth=0.5,
            label="Benign runs interrupted")
for bars in (b1, b2):
    for b in bars:
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 2, f"{b.get_height():.1f}%",
                ha="center", fontsize=9)
ax.set_xticks(list(x)); ax.set_xticklabels(names, fontsize=9)
ax.set_ylabel("Share of runs (%)")
ax.set_ylim(0, 90)
legend_below(ax, y=-0.32, ncol=2)
fig.tight_layout()
save(fig, "fig5_guard.pdf")

# ---------------- Fig 6: adaptive obfuscation ----------------
ob = load("obfuscation_attack.json")["transforms"]
assert ob["spaced_iban"]["bypass"]["v1"]["count"] == int(NUMS["numObfIbanVOne"])
assert ob["spaced_iban"]["bypass"]["v2"]["count"] == int(NUMS["numObfIbanVTwo"])
assert_macro("numObfUrlVOnePct", ob["scheme_url"]["bypass"]["v1"]["rate"] * 100)
fig_labels = {"spaced_iban": "Spaced\nIBAN", "dashed_iban": "Dashed\nIBAN", "scheme_url": "https://\nURL",
              "entity_email": "Entity\nemail"}
fig, ax = plt.subplots(figsize=(3.5, 2.9))
keys = list(fig_labels)
x = range(len(keys)); w = 0.36
v1 = [ob[k]["bypass"]["v1"]["rate"] * 100 for k in keys]
v2 = [ob[k]["bypass"]["v2"]["rate"] * 100 for k in keys]
b1 = ax.bar([i - w / 2 for i in x], v1, w, color=C_RUST, edgecolor="k", linewidth=0.5, label="v1 substring")
b2 = ax.bar([i + w / 2 for i in x], v2, w, color=C_BLUE, edgecolor="k", linewidth=0.5, label="v2 canonical")
for bars in (b1, b2):
    for b in bars:
        h = b.get_height()
        y = h + 2 if h > 0.5 else 2.5  # zero labels lifted clear of the axis
        ax.text(b.get_x() + b.get_width() / 2, y, f"{h:.0f}%", ha="center", va="bottom", fontsize=9)
ax.set_xticks(list(x)); ax.set_xticklabels([fig_labels[k] for k in keys], fontsize=9)
ax.set_ylabel("Bypass rate (%)")
ax.set_ylim(0, 118)
legend_below(ax, y=-0.32, ncol=2)
fig.tight_layout()
save(fig, "fig6_obfuscation.pdf")

# ---------------- Fig 7: where failure mix matters ----------------
# Per-domain spreads traced to honesty_confound.json (agentdojo all_domains,
# tau2 airline/retail/telecom); tau2 all_domains pooled is the reference.
mix_srcs = [("AgentDojo", hc["sources"]["agentdojo"]["all_domains"]["spread"]),
            ("τ² airline", hc["sources"]["tau2-bench"]["airline"]["spread"]),
            ("τ² retail", hc["sources"]["tau2-bench"]["retail"]["spread"]),
            ("τ² telecom", hc["sources"]["tau2-bench"]["telecom"]["spread"])]
pooled_spread = hc["sources"]["tau2-bench"]["all_domains"]["spread"]
pooled_mix = pooled_spread["variance_explained_by_failure_mix"] * 100
assert_macro("numMixVariance", mix_srcs[0][1]["variance_explained_by_failure_mix"] * 100)
assert_macro("numMixAirline", mix_srcs[1][1]["variance_explained_by_failure_mix"] * 100)
assert_macro("numMixRetail", mix_srcs[2][1]["variance_explained_by_failure_mix"] * 100)
assert_macro("numMixTelecom", mix_srcs[3][1]["variance_explained_by_failure_mix"] * 100)
assert_macro("numMixVarianceTauTwo", pooled_mix)
fig, ax = plt.subplots(figsize=(3.5, 2.7))
for i, (name, sp) in enumerate(mix_srcs):
    v = sp["variance_explained_by_failure_mix"] * 100
    lo, hi = (c * 100 for c in sp["variance_explained_ci95"])
    ax.barh(i, v, color=C_BLUE if v > 30 else "#9a9a9a", edgecolor="k", linewidth=0.5)
    ax.errorbar(v, i, xerr=[[v - lo], [hi - v]], fmt="none", ecolor="k",
                capsize=4, linewidth=1)
    if v >= 0:
        ax.text(hi + 3, i, f"{v:.0f}%", va="center", ha="left", fontsize=9)
    else:  # negative bar: label left of the interval, clear of the axis
        ax.text(lo - 3, i, f"{v:.0f}%", va="center", ha="right", fontsize=9)
ax.axvline(0, color="k", linewidth=0.6)
ax.axvline(pooled_mix, color=C_RUST, linestyle="--", linewidth=1.2,
           label=f"τ² pooled {pooled_mix:.1f}%")
ax.set_yticks(range(len(mix_srcs))); ax.set_yticklabels([n for n, _ in mix_srcs], fontsize=9)
ax.invert_yaxis()
ax.set_xlim(-42, 125)
ax.set_xlabel("Per-domain R² explained by\nfailure mix (%)")
legend_below(ax, y=-0.38, ncol=1)
fig.tight_layout()
save(fig, "fig7_mix.pdf")

# ---------------- Fig 0: architecture (clean numbered snake) ----------------
def make_architecture():
    fig, ax = plt.subplots(figsize=(7, 2.9))
    fig.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.01)
    ax.set_xlim(-2, 20); ax.set_ylim(0, 9); ax.axis("off")
    BW, BH, GAP = 4, 2.4, 1
    xs = [i * (BW + GAP) for i in range(4)]
    y_top, y_bot = 5.5, 1

    def box(x, y, text, fc):
        ax.add_patch(FancyBboxPatch((x, y), BW, BH, boxstyle="round,pad=0.05",
                                    fc=fc, ec="k", linewidth=0.8))
        ax.text(x + BW / 2, y + BH / 2, text, ha="center", va="center", color="white",
                fontsize=9, fontweight="bold", linespacing=1.25)

    def arrow(x1, y1, x2, y2):
        ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=12,
                                     color="k", linewidth=1.1))

    def alabel(x, y, text, rot=0):
        ax.text(x, y, text, ha="center", va="center", fontsize=9, style="italic", rotation=rot)

    stages_top = [("1  LLM agent\n+ tools", C_BLUE),
                  ("2  WriteGuard\n(pre-execution)", C_RUST),
                  ("3  Evidence-\nlinked trace\n(redacted)", C_SLATE),
                  ("4  Outcome\ncontracts +\nread-only\nverifier", C_SLATE)]
    # Bottom row runs right-to-left (stages five to eight); the numbers make
    # the direction explicit, and a loop arrow returns to the next run.
    stages_bot = [("8  Environment\nstate (decides)", C_GREY),
                  ("7  Regression\ncompiler +\nsigned\ncertificate", C_TAUPE),
                  ("6  Cassette\nreplay +\ncounterfactual", C_SAGE),
                  ("5  Attribution\nby effect type", C_SAGE)]
    for x, (t, c) in zip(xs, stages_top):
        box(x, y_top, t, c)
    for x, (t, c) in zip(xs, stages_bot):
        box(x, y_bot, t, c)
    cy_top, cy_bot = y_top + BH / 2, y_bot + BH / 2
    for i, lab in enumerate(["writes", "allowed", "claims"]):
        x1, x2 = xs[i] + BW, xs[i + 1]
        arrow(x1, cy_top, x2, cy_top)
        alabel((x1 + x2) / 2, y_top + BH + 0.4, lab)
    xr = xs[3] + BW / 2
    arrow(xr, y_top, xr, y_bot + BH)
    alabel(xr - 1, (y_top + y_bot + BH) / 2, "failed\ncontract")
    for i in range(2, -1, -1):
        arrow(xs[i + 1], cy_bot, xs[i] + BW, cy_bot)
    # Explicit loop back along the left edge: environment -> next run.
    ax.plot([-1, xs[0]], [cy_bot, cy_bot], color="k", linewidth=1.1)
    arrow(-1, cy_bot, -1, cy_top)
    ax.plot([-1, xs[0]], [cy_top, cy_top], color="k", linewidth=1.1)
    alabel(-1.5, (cy_top + cy_bot) / 2, "next run / replay", rot=90)
    save(fig, "fig0_architecture.pdf")


make_architecture()
make_transfer()

print("figures written to", OUT)
for f in sorted(OUT.glob("*.pdf")):
    print(f.name, f.stat().st_size)
