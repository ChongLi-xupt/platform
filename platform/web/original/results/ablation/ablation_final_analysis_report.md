# PFDM-CMOEA Final Ablation Study Analysis Report

**Experimental setup**: 6 variants x 4 scenarios x 10 independent repeats x 200 generations (pop=80), 240 runs in total
**Configuration**: A5 ablation bug fixed (near-feasible bias truly disabled); HV uses problem-prior reference point (P0-2); seeds fixed per trial (42+trial)
**Statistics**: mean +/- std; paired Wilcoxon signed-rank test (10 paired trials, same seeds)

---

## 1. Overall Results Table

### 1.1 Terminal HV and Feasibility Rate

| Variant | Medium | High-Hetero | Deadline-Tight | Security |
|------|--------|-------------|----------------|----------|
| **A0 Full** | 0.990 / 100% | 0.996 / 100% | 0.987 / 100% | 0.978 / 100% |
| A1 w/o SG-ET | 0.990 / 100% | 0.996 / 100% | 0.988 / 100% | 0.977 / 100% |
| A2 w/o DualMem | 0.988 / **13.0%** | 0.865 / **10.4%** | **0.000 / 0.8%** | 0.986 / **13.9%** |
| A3 w/o Repair | 0.889 / **10.8%** | **0.430 / 5.9%** | **0.000 / 0.6%** | 0.960 / **10.5%** |
| A4 w/o RefVec | 0.989 / 100% | 0.996 / 100% | 0.989 / 100% | 0.977 / 100% |
| A5 w/o NearFeas | 0.989 / 100% | 0.996 / 100% | **0.456 / 63.3%** | 0.977 / 100% |

(Format: terminal HV / feasibility rate; bold indicates significant degradation)

### 1.2 Convergence-Speed Metrics

| Variant | Deadline-Tight: HV@25 / TT90 / First-Feasible-Gen | High-Hetero: TT90 | Medium: TT90 |
|------|------------------------------------------|-------------------|--------------|
| **A0 Full** | 0.644 / 18.3 / 8.5 | 1.0 | 1.0 |
| A1 w/o SG-ET | 0.611 / 18.0 / 9.2 | 1.0 | 1.0 |
| A3 w/o Repair | 0.000 / >200 / 127.7 | 114.7 | 22.6 |
| A5 w/o NearFeas | 0.313 / 135.2 / 87.5 | 1.0 | 1.0 |

---

## 2. Per-Module Effect Analysis

### A2 Dual-Membrane System (DualMem) -- Structural Cornerstone (strong evidence)

- **Feasibility rate collapses completely**: drops to 0.8%-13.9% in all scenarios (Full = 100%), and does not recover within 200 generations -- an **irreversible structural failure**
- HV degradation is most severe on hard scenarios: deadline_tight **HV=0**, high_hetero **HV=0.865**
- **HV-paradox warning**: in the security scenario, NoDualMem HV (0.986) is actually **higher** than Full (0.978) -- because after the feasible membrane is removed, the HV computation admits many solutions with aggressive objective values but **infeasible** (feasibility only 13.9%). **In the paper, HV must be interpreted together with the feasibility rate**, which is exactly the correct usage of the prior-based reference point after the P0-2 revision
- Mechanism: no feasible membrane -> infeasible solutions dominate selection pressure -> the algorithm 'forgets' what a feasible solution is

### A3 Fast Repair -- Lifeline for Hard Scenarios (strong evidence)

- Catastrophic failure on hard scenarios: high_hetero **HV=0.430**, deadline_tight **HV=0**
- First feasible generation delayed from ~9 to **128 generations** (deadline) -- without repair, feasible-solution discovery nearly stalls
- TT90 surges from 1-18 to **115-201 generations** (high_hetero 114.7, deadline >200)
- Even on easy scenarios (medium), TT90 rises from 1.0 to 22.6; on security HV drops to 0.960 and TT90 from 1.0 to 9.2
- Mechanism: offspring repair at repair_prob=0.35 directly pulls violating solutions back to the feasible boundary; it is the primary engine of feasibility discovery

### A5 Near-Feasible Bias (NearFeas) -- Effect Emerges After Bug Fix (strong evidence, new finding)

**This is the core incremental finding after fixing the A5 ablation floor bug**:
- **deadline_tight: HV 0.987->0.456 (D=0.53, p<0.0001), feasibility 100%->63.3%, TT90 18->135, first-feasible 8.5->87.5** -- under tight constraints the near-feasible bias is the third pillar after dual-membrane/repair
- Easy scenarios (medium/high_hetero/security): terminal difference <0.001 but statistically significant (p<0.05) -- mild effect
- Mechanism: EM selection retains the 20% least-violating infeasible solutions, providing a 'scaffold' at the feasible boundary; random sampling (after ablation) loses boundary information, delaying feasible-solution discovery by ~80 generations under tight constraints

### A4 Reference Vectors (RefVec) -- Mild but Universal (moderate evidence)

- Terminal HV decreases slightly but **statistically significantly** in all scenarios (D=-0.0003~-0.005, p<0.05)
- **Interesting trade-off**: deadline_tight converges faster early (HV@25: 0.717 vs 0.644) -- without reference vectors selection pressure is more concentrated and climbs faster, but convergence quality is slightly lower and unstable under a low 50-generation budget (previous 50-gen experiment: 0.876+/-0.152)
- Paper narrative: reference vectors trade a slight early-convergence speed for diversity and stability of the solution set

### A1 SG-ET Elite Transfer -- Not Measurable Under 200-Gen Sufficient Budget (needs honest reporting)

- Terminal HV across 4 scenarios: almost no difference from Full (|D|<=0.0007); removing it in deadline_tight is even **slightly better** (D=+0.0007, p=0.024)
- Removing it in security is slightly worse (D=-0.0006, p=0.032) -- the only positive signal but tiny in magnitude
- Although statistically significant, the difference is ~0.0006 in magnitude, i.e. noise-level fluctuation; under a 200-gen budget each region's independent convergence is long complete, so the acceleration value of transfer is fully diluted
- **Suggested paper wording**: *"Under a sufficient convergence budget (200 generations), each region can independently reach the same solution quality, so SG-ET gains tend to be neutral; its value is expected to manifest in deployments with strictly limited computation budgets or intermittently reachable regions."* (For positive evidence, short-budget / intermittent-connectivity experiments could be added; this ablation protocol does not cover them)

---

## 3. Module Importance Ranking (synthesizing 4-scenario evidence)

| Rank | Module | Evidence Strength | Strongest Degradation Scenario |
|------|------|----------|--------------|
| 1 | A2 Dual-Membrane | ★★★★★ | deadline_tight (HV=0, feasibility 0.8%) |
| 2 | A3 Fast Repair | ★★★★★ | high_hetero (HV=0.430) / deadline_tight (HV=0) |
| 3 | A5 Near-Feasible Bias | ★★★★☆ | deadline_tight (HV=0.456, first-feasible 87.5 gen) |
| 4 | A4 Reference Vectors | ★★☆☆☆ | slight-but-significant across all scenarios (D~0.001-0.005) |
| 5 | A1 SG-ET Transfer | ★☆☆☆☆ | 4 scenarios |D-HV|<=0.0007 (noise level) |

## 4. Significance Test Summary (Wilcoxon, n=10 paired)

- A2/A3/A5 HV degradation on hard scenarios is all **p<0.0001** (**)
- A4 p<0.05 (*) in all 4 scenarios
- A1: D-HV positive in medium/deadline (removal better) with p<0.05, negative in security with p<0.05 -- the difference is real but ~0.0006 in magnitude, noise-level fluctuation
- TT90: A3/A5 slowdowns all p<0.0001

## 5. Suggestions for Paper Revision

1. **Update Table II**: replace with this data (with true std, and the A5-fixed deadline_tight result)
2. **Add columns**: HV@gen25 and TT90 -- they capture convergence-speed differences that terminal HV flattens (A3/A5 evidence is mainly in these two columns)
3. **Must add a section 'HV-Feasibility Joint Interpretation'**: the NoDualMem HV>Full phenomenon in the security scenario is a point reviewers will certainly ask about; explain proactively (infeasible solutions have aggressive objective values but violate constraints; the prior-based reference point HV does not filter feasibility)
4. **Report A1 honestly**: position it as an 'acceleration mechanism for budget-limited scenarios'; do not claim universal gain
5. **A5 as a new selling point**: after the floor-bug fix, 'near-feasible bias contributes D-HV=0.53 under tight constraints' is one of the strongest new ablation results in the paper

## 6. File Index

- Raw data: `results/ablation/ablation_{scenario}_v{0|3}_{3|6}.json` (8 shards, with per-trial metrics and per-generation curves)
- Summary statistics: `results/ablation/analysis_summary.json`
- Paper figures: `figures/ablation_final/fig1~fig5` (300 DPI PNG)
- Experiment script: `experiments/run_ablation_final.py`; analysis script: `experiments/analyze_ablation_final.py`
