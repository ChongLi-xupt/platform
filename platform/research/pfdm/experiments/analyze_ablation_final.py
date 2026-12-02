# -*- coding: utf-8 -*-
"""
Final ablation experiment analysis and summary
- Merge the sharded results under results/ablation/
- Output: consolidated statistics table + per-module effect analysis + 300-DPI paper-quality figures
"""
import sys
import os
import json
import glob
import numpy as np

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
os.chdir(PROJECT_DIR)

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["Times New Roman", "DejaVu Serif"],
    "axes.unicode_minus": False,
    "figure.dpi": 300,
})

SCENARIOS = ["medium", "high_heterogeneity", "deadline_tight",
             "security_sensitive"]
SCEN_LABEL = {
    "medium": "Medium",
    "high_heterogeneity": "High-Hetero",
    "deadline_tight": "Deadline-Tight",
    "security_sensitive": "Security-Sens",
}
VARIANT_ORDER = ["A0_Full", "A1_NoFed", "A2_NoDualMem", "A3_NoRepair",
                 "A4_NoRefVec", "A5_NoNearFeasible"]
VARIANT_LABEL = {
    "A0_Full": "Full",
    "A1_NoFed": "w/o SG-ET",
    "A2_NoDualMem": "w/o DualMem",
    "A3_NoRepair": "w/o Repair",
    "A4_NoRefVec": "w/o RefVec",
    "A5_NoNearFeasible": "w/o NearFeas",
}
VARIANT_COLOR = {
    "A0_Full": "#2563eb",
    "A1_NoFed": "#dc2626",
    "A2_NoDualMem": "#16a34a",
    "A3_NoRepair": "#d97706",
    "A4_NoRefVec": "#7c3aed",
    "A5_NoNearFeasible": "#0891b2",
}

OUT_DIR = os.path.join(PROJECT_DIR, "results", "ablation")
PLOT_DIR = os.path.join(PROJECT_DIR, "figures", "ablation_final")
os.makedirs(PLOT_DIR, exist_ok=True)


def load_merged():
    data = {}
    for scen in SCENARIOS:
        merged = {}
        for part in sorted(glob.glob(os.path.join(OUT_DIR, f"ablation_{scen}_v*.json"))):
            with open(part, encoding="utf-8") as f:
                merged.update(json.load(f))
        data[scen] = merged
    return data


def paired_test(x, y):
    """Paired Wilcoxon signed-rank test (try scipy); fall back to sign test on failure"""
    x, y = np.asarray(x, float), np.asarray(y, float)
    d = x - y
    d = d[d != 0]
    n = len(d)
    if n < 5:
        return float("nan"), float("nan")
    try:
        from scipy.stats import wilcoxon
        stat, p = wilcoxon(x, y)
        return float(stat), float(p)
    except Exception:
        r_plus = int(np.sum(d > 0))
        p = 2 * min(r_plus, n - r_plus)
        from math import comb
        p = min(1.0, p / comb(n, n // 2) if n > 0 else 1.0)
        return float(r_plus), float(p)


def main():
    data = load_merged()

    # ============ 1. Consolidated statistics table ============
    print("=" * 130)
    print("Final ablation summary (200 gen x 10 repeats x 4 scenarios, after A5 fix)")
    print("=" * 130)

    summary_table = {}
    for scen in SCENARIOS:
        print(f"\n### {SCEN_LABEL[scen]} ({scen})")
        print(f"{'Variant':<18} {'HV':>14} {'Feas%':>12} {'HV@25':>8} {'HV@50':>8} "
              f"{'HV@100':>8} {'TT90':>7} {'1stFeas':>8}")
        print("-" * 100)
        a0 = data[scen].get("A0_Full")
        for v in VARIANT_ORDER:
            r = data[scen].get(v)
            if r is None:
                continue
            row = (f"{VARIANT_LABEL[v]:<18} "
                   f"{r['hv_mean']:>10.4f}±{r['hv_std']:.3f} "
                   f"{r['feasible_ratio_mean']*100:>8.1f}±{r['feasible_ratio_std']*100:.1f} "
                   f"{r['hv_at']['25']['mean']:>8.4f} "
                   f"{r['hv_at']['50']['mean']:>8.4f} "
                   f"{r['hv_at']['100']['mean']:>8.4f} "
                   f"{r['tt90_mean']:>7.1f} "
                   f"{r['first_feasible_gen_mean']:>8.1f}")
            print(row)
            summary_table[f"{scen}|{v}"] = {
                "hv_mean": r["hv_mean"], "hv_std": r["hv_std"],
                "feasible": r["feasible_ratio_mean"],
                "hv_at_25": r["hv_at"]["25"]["mean"],
                "hv_at_50": r["hv_at"]["50"]["mean"],
                "hv_at_100": r["hv_at"]["100"]["mean"],
                "tt90": r["tt90_mean"],
                "first_feasible_gen": r["first_feasible_gen_mean"],
            }
        print("-" * 100)

    # ============ 2. Significance tests: each variant vs A0 (paired, same trial seeds) ============
    print("\n" + "=" * 130)
    print("Paired significance test (each variant vs A0_Full, 10 paired trials, Wilcoxon signed-rank)")
    print("=" * 130)
    sig_results = {}
    for scen in SCENARIOS:
        a0 = data[scen]["A0_Full"]
        for v in VARIANT_ORDER[1:]:
            r = data[scen][v]
            hv0 = [t["hv"] for t in a0["trial_details"]]
            hvv = [t["hv"] for t in r["trial_details"]]
            tt0 = [t["tt90"] for t in a0["trial_details"]]
            ttv = [t["tt90"] for t in r["trial_details"]]
            _, p_hv = paired_test(hv0, hvv)
            _, p_tt = paired_test(tt0, ttv)
            d_hv = r["hv_mean"] - a0["hv_mean"]
            d_tt = r["tt90_mean"] - a0["tt90_mean"]
            sig_results[f"{scen}|{v}"] = {
                "delta_hv": d_hv, "p_hv": p_hv,
                "delta_tt90": d_tt, "p_tt90": p_tt,
                "sig_hv": bool(p_hv < 0.05) if not np.isnan(p_hv) else False,
                "sig_tt90": bool(p_tt < 0.05) if not np.isnan(p_tt) else False,
            }
            star_hv = "**" if p_hv < 0.01 else ("*" if p_hv < 0.05 else "ns")
            star_tt = "**" if p_tt < 0.01 else ("*" if p_tt < 0.05 else "ns")
            print(f"{SCEN_LABEL[scen]:<14} {VARIANT_LABEL[v]:<16} "
                  f"ΔHV={d_hv:+.4f} (p={p_hv:.4f} {star_hv})  "
                  f"ΔTT90={d_tt:+.1f} (p={p_tt:.4f} {star_tt})")

    # ============ 3. Figures ============
    # Fig 1: terminal HV grouped bar chart by scenario
    fig, ax = plt.subplots(figsize=(11, 5))
    x = np.arange(len(SCENARIOS))
    w = 0.13
    for i, v in enumerate(VARIANT_ORDER):
        vals = [data[s][v]["hv_mean"] for s in SCENARIOS]
        errs = [data[s][v]["hv_std"] for s in SCENARIOS]
        ax.bar(x + (i - 2.5) * w, vals, w, yerr=errs, capsize=2,
               label=VARIANT_LABEL[v], color=VARIANT_COLOR[v], alpha=0.88,
               error_kw={"lw": 0.7})
    ax.set_xticks(x)
    ax.set_xticklabels([SCEN_LABEL[s] for s in SCENARIOS], fontsize=9)
    ax.set_ylabel("Hypervolume (HV)")
    ax.set_title("Ablation: Final HV across Scenarios (200 gen, 10 runs)")
    ax.legend(fontsize=8, ncol=3, loc="lower left")
    ax.grid(axis="y", alpha=0.3, lw=0.5)
    ax.set_ylim(0, 1.08)
    fig.tight_layout()
    fig.savefig(os.path.join(PLOT_DIR, "fig1_final_hv.png"), dpi=300)
    plt.close(fig)

    # Fig 2: feasibility rate
    fig, ax = plt.subplots(figsize=(11, 5))
    for i, v in enumerate(VARIANT_ORDER):
        vals = [data[s][v]["feasible_ratio_mean"] * 100 for s in SCENARIOS]
        errs = [data[s][v]["feasible_ratio_std"] * 100 for s in SCENARIOS]
        ax.bar(x + (i - 2.5) * w, vals, w, yerr=errs, capsize=2,
               label=VARIANT_LABEL[v], color=VARIANT_COLOR[v], alpha=0.88,
               error_kw={"lw": 0.7})
    ax.set_xticks(x)
    ax.set_xticklabels([SCEN_LABEL[s] for s in SCENARIOS], fontsize=9)
    ax.set_ylabel("Feasible Ratio (%)")
    ax.set_title("Ablation: Feasible Ratio across Scenarios")
    ax.legend(fontsize=8, ncol=3, loc="lower left")
    ax.grid(axis="y", alpha=0.3, lw=0.5)
    fig.tight_layout()
    fig.savefig(os.path.join(PLOT_DIR, "fig2_feasibility.png"), dpi=300)
    plt.close(fig)

    # Fig 3: early convergence HV@25 / TT90 dual-panel
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.6))
    for i, v in enumerate(VARIANT_ORDER):
        vals = [data[s][v]["hv_at"]["25"]["mean"] for s in SCENARIOS]
        axes[0].bar(x + (i - 2.5) * w, vals, w, label=VARIANT_LABEL[v],
                    color=VARIANT_COLOR[v], alpha=0.88)
        tt = [data[s][v]["tt90_mean"] for s in SCENARIOS]
        axes[1].bar(x + (i - 2.5) * w, tt, w, label=VARIANT_LABEL[v],
                    color=VARIANT_COLOR[v], alpha=0.88)
    axes[0].set_xticks(x); axes[0].set_xticklabels([SCEN_LABEL[s] for s in SCENARIOS], fontsize=8)
    axes[0].set_ylabel("HV @ gen25"); axes[0].set_title("Early Convergence Quality (gen 25)")
    axes[0].legend(fontsize=7, ncol=2); axes[0].grid(axis="y", alpha=0.3, lw=0.5)
    axes[1].set_xticks(x); axes[1].set_xticklabels([SCEN_LABEL[s] for s in SCENARIOS], fontsize=8)
    axes[1].set_ylabel("TT90 (generations)")
    axes[1].set_title("Time-to-90%HV (lower = faster)")
    axes[1].legend(fontsize=7, ncol=2); axes[1].grid(axis="y", alpha=0.3, lw=0.5)
    fig.tight_layout()
    fig.savefig(os.path.join(PLOT_DIR, "fig3_early_convergence.png"), dpi=300)
    plt.close(fig)

    # Fig 4: security-scenario HV convergence curve (A0/A2 crossover, illustrating the HV paradox) + deadline_tight convergence curve
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.6))
    for v, c, ls in [("A0_Full", "#2563eb", "-"), ("A2_NoDualMem", "#16a34a", "--")]:
        curves = data["security_sensitive"][v]["nd_hv_curves"]
        L = min(len(cv) for cv in curves)
        mc = [np.mean([cv[g] for cv in curves]) for g in range(L)]
        sd = [np.std([cv[g] for cv in curves]) for g in range(L)]
        gs = np.arange(1, L + 1)
        axes[0].plot(gs, mc, ls, color=c, lw=1.6, label=VARIANT_LABEL[v])
        axes[0].fill_between(gs, np.array(mc) - np.array(sd), np.array(mc) + np.array(sd),
                             color=c, alpha=0.13)
    axes[0].set_xlabel("Generation"); axes[0].set_ylabel("HV (mean±std)")
    axes[0].set_title("Security-Sens: HV Convergence (A0 vs A2)")
    axes[0].legend(fontsize=8); axes[0].grid(alpha=0.3, lw=0.5)

    # deadline_tight scenario convergence curve
    for v, c, ls in [("A0_Full", "#2563eb", "-"), ("A2_NoDualMem", "#16a34a", "--"),
                     ("A3_NoRepair", "#d97706", ":")]:
        curves = data["deadline_tight"][v]["nd_hv_curves"]
        L = min(len(cv) for cv in curves)
        mc = [np.mean([cv[g] for cv in curves]) for g in range(L)]
        axes[1].plot(np.arange(1, L + 1), mc, ls, color=c, lw=1.6, label=VARIANT_LABEL[v])
    axes[1].set_xlabel("Generation"); axes[1].set_ylabel("HV (mean)")
    axes[1].set_title("Deadline-Tight: HV Convergence")
    axes[1].legend(fontsize=8); axes[1].grid(alpha=0.3, lw=0.5)
    fig.tight_layout()
    fig.savefig(os.path.join(PLOT_DIR, "fig4_convergence_curves.png"), dpi=300)
    plt.close(fig)

    # Fig 5: delta-HV vs A0 heatmap (scenario x variant), terminal/early two-panel
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.2))
    for ax_i, key, ttl in [(axes[0], "final", "Terminal ΔHV (200 gen)"),
                           (axes[1], "gen25", "Early ΔHV@gen25")]:
        mat = np.zeros((len(VARIANT_ORDER) - 1, len(SCENARIOS)))
        for vi, v in enumerate(VARIANT_ORDER[1:]):
            for si, s in enumerate(SCENARIOS):
                if key == "final":
                    mat[vi, si] = data[s][v]["hv_mean"] - data[s]["A0_Full"]["hv_mean"]
                else:
                    mat[vi, si] = (data[s][v]["hv_at"]["25"]["mean"]
                                   - data[s]["A0_Full"]["hv_at"]["25"]["mean"])
        im = ax_i.imshow(mat, cmap="RdBu", vmin=-0.5, vmax=0.5, aspect="auto")
        ax_i.set_xticks(range(len(SCENARIOS)))
        ax_i.set_xticklabels([SCEN_LABEL[s] for s in SCENARIOS], fontsize=8)
        ax_i.set_yticks(range(len(VARIANT_ORDER) - 1))
        ax_i.set_yticklabels([VARIANT_LABEL[v] for v in VARIANT_ORDER[1:]], fontsize=8)
        for vi in range(mat.shape[0]):
            for si in range(mat.shape[1]):
                ax_i.text(si, vi, f"{mat[vi, si]:+.3f}", ha="center", va="center",
                          fontsize=7.5,
                          color="white" if abs(mat[vi, si]) > 0.3 else "black")
        ax_i.set_title(ttl, fontsize=10)
        plt.colorbar(im, ax=ax_i, fraction=0.035)
    fig.suptitle("Ablation Degradation vs Full (blue = better than Full)", fontsize=11)
    fig.tight_layout()
    fig.savefig(os.path.join(PLOT_DIR, "fig5_delta_heatmap.png"), dpi=300)
    plt.close(fig)

    # Save summary
    with open(os.path.join(OUT_DIR, "analysis_summary.json"), "w", encoding="utf-8") as f:
        json.dump({"table": summary_table, "significance": sig_results},
                  f, indent=2, ensure_ascii=False)
    print(f"\nFigures saved to {PLOT_DIR}")
    print("Summary saved to results/ablation/analysis_summary.json")


if __name__ == "__main__":
    main()
