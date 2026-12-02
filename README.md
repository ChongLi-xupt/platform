# PFDM-CMOEA

本地集成版包含 PFDM-CMOEA 原仓库的 `core/` 和 `experiments/`。Web 平台从仓库根目录加载 PFDM-CMOEA，Edge-FML 通过 `platform/edge_fml/` 中的 Python 移植运行。原 MATLAB 实现位于 `extensions/Edge-FML/`，用于核对算法、基准和实验配置。部署和评价方法见 [平台说明](platform/INTEGRATION.md)。

**Personalized Federated Dual-Membrane Constrained Multi-Objective Evolutionary Algorithm** for joint task offloading and resource allocation in heterogeneous edge computing environments.

This repository contains the complete, runnable source code of PFDM-CMOEA, five baseline algorithms, the ablation-study framework, and the statistical analysis pipeline used in the paper.

## Problem

Multiple edge regions, each with a set of heterogeneous servers, must jointly optimize the placement and resource provisioning of delay-sensitive tasks. The problem is a constrained multi-objective optimization problem (CMOP) with three objectives:

| Objective | Description |
|---|---|
| `f1` | Total weighted task delay |
| `f2` | Total energy consumption (DVFS model, P ∝ f³) |
| `f3` | Total security risk |

subject to four hard constraints: unique task–server assignment (C1), CPU capacity (C2), bandwidth capacity (C3), and per-task deadlines (C4). Security is handled as a *soft* objective (f3); for the critical task subset C (tasks whose security level exceeds a threshold), security violations additionally enter the hierarchical violation vector used to compare infeasible solutions.

## Algorithm Overview

PFDM-CMOEA combines:

1. **Similarity-Gated Elite Transfer (SG-ET)** — cross-region elite migration gated by inter-region similarity (resource pressure, task profile, objectives/feasibility, niche occupancy). *Note:* although class/parameter names in the code retain the word "federation" for backward compatibility, the mechanism is an island-model elite transfer, **not** Federated Learning — there is no model-parameter aggregation, no gradients, and no local-training/global-round nesting.
2. **Dual-membrane constraint handling** — a Feasible Membrane (FM) and an Exploration Membrane (EM) with pattern-stratified near-feasible retention, inspired by C-TAEA.
3. **Reference-vector-guided selection** — objective normalization and Angle-Penalized Distance (APD), inspired by RVEA.
4. **Fast repair operator** — deterministic, deadline- and security-aware reassignment/reallocation.

## Repository Structure

```
PFDM-CMOEA/
├── README.md
├── LICENSE                  # MIT License
├── requirements.txt
├── core/
│   ├── my_pfdm_cmoea3.py    # PFDM-CMOEA algorithm + scenario factory + prior-based HV reference points
│   ├── comparison_algorithms.py  # Baselines: MOPSO-CD, DRLOS-EMCMO, IMTCMO, IMTCMO-BS, MTDMS (+ optional pymoo wrappers)
│   ├── statistical_upgrade.py    # A12 effect size, bootstrap CIs, Holm correction, pure-numpy Wilcoxon
│   └── generate_report.py        # HTML report generator used by the demo entry point
└── experiments/
    ├── run_comparison.py         # Single-scenario comparison experiment
    ├── run_full_comparison.py    # Full comparison: 6 algorithms x 4 scenarios x 10 repeats x 200 generations
    ├── ablation_study.py         # Ablation framework (6 variants)
    ├── run_full_ablation.py      # Full ablation: 6 variants x 4 scenarios x 10 repeats x 200 generations
    ├── analyze_results_200gen.py # Statistical analysis + figures + Markdown report from the JSON results
    └── plot_comparison_final.py  # Final publication-style comparison figures
```

## Requirements

- Python 3.8+
- `numpy`
- `matplotlib`
- `scipy` (optional — enables faster statistical tests; a pure-numpy fallback is provided)
- `pymoo` (optional — only needed for the NSGA-III wrapper baseline; all results in the paper use the five self-contained baselines above)

```bash
pip install -r requirements.txt
```

## Quick Start

```bash
cd PFDM-CMOEA
python -c "
import sys; sys.path.insert(0, 'core')
from my_pfdm_cmoea3 import PFDM_CMOEA_PlusPlus, ScenarioFactory, set_seed
set_seed(42)
algo = PFDM_CMOEA_PlusPlus(region_configs=ScenarioFactory.medium(),
                           pop_size=40, max_generations=50, verbose=False)
fronts = algo.run()
print({rid: len(front) for rid, front in fronts.items()})
"
```

## Reproducing the Paper Experiments

### 1. Comparison experiment (Table III / Fig. results)

```bash
python experiments/run_full_comparison.py
```

Runs 6 algorithms (PFDM-CMOEA, MOPSO-CD, DRLOS-EMCMO, IMTCMO, IMTCMO-BS, MTDMS) on 4 scenarios (`medium`, `high_heterogeneity`, `deadline_tight`, `security_sensitive`) with 10 independent repetitions and 200 generations each (population size 80; 240 runs in total). Results are written incrementally to `comparison_results/{scenario}_results.json`, so interrupted runs can be resumed.

A single scenario can be run via:

```bash
python experiments/run_comparison.py
```

(edit the `SCENARIOS`/`ALGORITHMS` lists in `main()`, or import `run_comparison_experiment` directly).

### 2. Ablation study (Table II)

```bash
python experiments/run_full_ablation.py
```

Evaluates six variants — Full, NoTransfer, NoDualMem, NoRepair, NoRefVec, NoNearFeasible — on the same 4 scenarios x 10 repeats x 200 generations protocol. Output: `ablation_results/ablation_{scenario}_200gen_10rep.json`.

For a quick check:

```bash
python experiments/ablation_study.py --scenario medium --repeats 2 --generations 30 --quick
```

### 3. Statistical analysis and figures

```bash
python experiments/analyze_results_200gen.py    # A12 + Wilcoxon + Holm, figures, Markdown report
python experiments/plot_comparison_final.py     # publication-style comparison figures
```

## Evaluation Protocol

- **Metrics:** hypervolume (HV), feasibility ratio, mean delay, mean energy, mean security risk.
- **HV reference points:** derived from *problem priors* (algorithm-independent nadir estimates x 1.1), shared by all algorithms — no circular dependence on any algorithm's output.
- **Statistical tests:** Vargha–Delaney A12 effect size, Wilcoxon signed-rank test (pure-numpy implementation provided), Holm–Bonferroni family-wise correction, bootstrap 95% confidence intervals.
- **Reproducibility:** seeds are fixed per trial (`set_seed(42 + trial)`); identical seeds and code reproduce the reported results exactly.

## Scenarios

| Scenario | Key characteristic |
|---|---|
| `medium` | Balanced difficulty across regions |
| `high_heterogeneity` | Regions differ strongly in capacity / deadline / security demands |
| `deadline_tight` | Uniformly tight deadlines; feasible solutions are sparse |
| `security_sensitive` | High-security tasks vs. low-security servers; non-zero f3 range |

Additional scenarios (e.g., mentor/student regions designed to expose the warm-start value of elite transfer) are available in `ScenarioFactory` within `core/my_pfdm_cmoea3.py`.

## Citation

If you use this code, please cite the associated paper:

```bibtex
@article{pfdmcmoea2026,
  title   = {PFDM-CMOEA: A Personalized Federated Dual-Membrane Constrained Multi-Objective Evolutionary Algorithm for Task Offloading in Heterogeneous Edge Computing},
  author  = {Shouheng Tuo, Chong Li, Ye Tian, Yixin Yang, and Huiying Hu},
  year    = {2026},
  note    = {Under review}
}
```

## License

This project is licensed under the MIT License — see [LICENSE](LICENSE).
