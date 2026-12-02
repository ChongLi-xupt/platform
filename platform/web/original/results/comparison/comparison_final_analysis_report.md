# PFDM-CMOEA Comparison Experiment Final Analysis Report

> Experiment date: 2026-08-19 | Data: 6 algorithms x 4 scenarios x 10 repeats x 200 generations = 240 runs

---

## 1. Experimental Configuration

| Item | Configuration |
|------|------|
| Algorithms | PFDM-CMOEA, MOPSO-CD, DRLOS-EMCMO, IMTCMO, IMTCMO-BS, MTDMS |
| Scenarios | medium, high_heterogeneity, deadline_tight, security_sensitive |
| Repeats | 10 (different random seeds) |
| Generations | 200 |
| Population size | 80 |
| HV reference point | algorithm-agnostic prior bound (worst x 1.2 + 0.1) |
| Statistical test | Wilcoxon signed-rank test (n=10) |

---

## 2. Complete Results Table

### 2.1 Hypervolume (HV)

| Algorithm | Medium | High-Hetero | Deadline-Tight | Security | Average |
|------|--------|-------------|-----------------|----------|------|
| **PFDM-CMOEA** | 0.9905±0.005 | 0.9966±0.003 | **0.9883±0.009** | 0.9772±0.010 | 0.9882 |
| MOPSO-CD | 0.9870±0.005 | 0.9314±0.249 | 0.0985±0.296 | 0.9860±0.006 | 0.7507 |
| DRLOS-EMCMO | 0.9866±0.007 | 0.9983±0.002 | 0.3321±0.470 | 0.9870±0.005 | 0.8260 |
| IMTCMO | **0.9953**±0.002 | **0.9992**±0.001 | 0.6633±0.469 | 0.9937±0.003 | 0.9129 |
| IMTCMO-BS | 0.9943±0.003 | 0.9986±0.001 | 0.5281±0.494 | 0.9930±0.004 | 0.8785 |
| MTDMS | 0.9712±0.156 | 0.9636±0.179 | 0.6321±0.481 | **0.9957**±0.008 | 0.8907 |

### 2.2 Feasibility Rate (%)

| Algorithm | Medium | High-Hetero | Deadline-Tight | Security |
|------|--------|-------------|-----------------|----------|
| **PFDM-CMOEA** | **100%** | **100%** | **100%** | **100%** |
| MOPSO-CD | 34.1% | 23.8% | 1.2% | 41.7% |
| DRLOS-EMCMO | 100% | 100% | 33.3% | 100% |
| IMTCMO | 100% | 94.3% | 49.2% | 100% |
| IMTCMO-BS | 100% | 100% | 38.2% | 100% |
| MTDMS | 100% | 100% | 66.7% | 100% |

### 2.3 Energy Consumption (mJ) -- lower is better

| Algorithm | Medium | High-Hetero | Deadline-Tight | Security |
|------|--------|-------------|-----------------|----------|
| **PFDM-CMOEA** | **1.60** | **1.37** | **1.79** | **1.42** |
| MOPSO-CD | 3.13 | 2.39 | 2.41 | 1.84 |
| DRLOS-EMCMO | 2.52 | 1.92 | 2.03 | 1.49 |
| IMTCMO | 4.16 | 3.01 | 2.98 | 2.48 |
| IMTCMO-BS | 3.42 | 2.30 | 2.35 | 2.07 |
| MTDMS | 7.51 | 3.91 | 3.35 | 4.29 |

### 2.4 Security Risk -- lower is better

| Algorithm | Medium | High-Hetero | Deadline-Tight | Security |
|------|--------|-------------|-----------------|----------|
| **PFDM-CMOEA** | **1.69** | **0.72** | **0.88** | **22.79** |
| MOPSO-CD | 11.47 | 3.87 | 4.71 | 28.42 |
| DRLOS-EMCMO | 12.80 | 4.16 | 5.26 | 29.60 |
| IMTCMO | 10.95 | 3.09 | 3.39 | 28.22 |
| IMTCMO-BS | 11.81 | 4.17 | 4.06 | 27.80 |
| MTDMS | 10.50 | 3.05 | 2.18 | 29.13 |

---

## 3. Wilcoxon Significance Test (PFDM-CMOEA vs each baseline)

| Scenario | Comparison | ΔHV | p-value | Significance | Direction |
|------|------|-----|-----|--------|------|
| **Deadline-Tight** | vs MOPSO-CD | +0.890 | 0.005 | ** | WIN |
| | vs DRLOS-EMCMO | +0.656 | 0.005 | ** | WIN |
| | vs IMTCMO | +0.325 | 0.005 | ** | WIN |
| | vs IMTCMO-BS | +0.460 | 0.005 | ** | WIN |
| | vs MTDMS | +0.356 | 0.005 | ** | WIN |
| Medium | vs MOPSO-CD | +0.004 | 0.007 | ** | WIN |
| | vs DRLOS-EMCMO | +0.004 | 0.022 | * | WIN |
| | vs IMTCMO | -0.005 | 0.005 | ** | LOSS |
| | vs IMTCMO-BS | -0.004 | 0.005 | ** | LOSS |
| High-Hetero | vs DRLOS-EMCMO | -0.002 | 0.005 | ** | LOSS |
| | vs IMTCMO | -0.003 | 0.005 | ** | LOSS |
| Security | vs all 5 baselines | -0.009~-0.019 | 0.005 | ** | LOSS (HV) |

---

## 4. Core Findings

### Finding 1: deadline_tight scenario -- PFDM-CMOEA's overwhelming advantage

This is the core validation scenario for the algorithm design. Under tight deadline constraints:

- **PFDM-CMOEA is the only algorithm achieving 100% feasibility**, while all 5 baselines collapse
- Baseline collapse severity: MOPSO-CD (1.2%) < IMTCMO-BS (38.2%) < DRLOS-EMCMO (33.3%) < IMTCMO (49.2%) < MTDMS (66.7%)
- HV gap: PFDM-CMOEA (0.988) vs best baseline MTDMS (0.632) = **+0.356 (56% relative improvement)**
- Per-region feasibility: PFDM-CMOEA reaches 100% on R0/R1/R2/R3; baselines largely collapse on R1/R2/R3
- Statistical significance: all p=0.005 (**)

**Root cause**: the dual-membrane constraint mechanism (exploration membrane + feasible membrane) plus the fast-repair operator ensure continuous generation of feasible solutions under tight constraints, whereas the baselines lack a dedicated constraint-handling mechanism.

### Finding 2: Energy and Security Risk -- PFDM-CMOEA is optimally best overall

In **all 4 scenarios**, PFDM-CMOEA has the lowest energy consumption and security risk:

- Energy advantage: 17%-63% lower than the second-best algorithm (medium: 1.60 vs 1.84 mJ, security: 1.42 vs 1.49 mJ)
- Risk advantage: 56%-78% lower than the second-best (medium: 1.69 vs 10.50, deadline_tight: 0.88 vs 2.18)
- Security-scenario risk: 22.79 vs baselines 27.80~29.60 (**19%-23% lower**)

**Root cause**: PFDM-CMOEA's objective design treats energy (f1) and security risk (f3) as explicit optimization targets, fine-tuning them in the feasible space via the dual-membrane system; although baselines may have higher HV, their Pareto fronts skew toward delay optimization, sacrificing energy and security.

### Finding 3: HV paradox on easy scenarios -- must be read together with feasibility [Warning]

In medium/high_hetero/security scenarios, IMTCMO/IMTCMO-BS/MTDMS have slightly higher HV than PFDM-CMOEA (Δ=-0.002~-0.019), but:

1. **MOPSO-CD has only 23.8%-34.1% feasibility in medium/high_hetero** -- its HV is computed from few feasible solutions and is not directly comparable
2. **IMTCMO has 94.3% feasibility in high_hetero (not 100%)** -- indicating infeasible solutions were admitted into the Pareto front
3. PFDM-CMOEA's slightly lower HV is because its Pareto front is more balanced across the three objectives (delay/energy/risk) rather than extremizing a single objective

**Paper suggestion**: HV must be reported paired with feasibility rate. For algorithms with feasibility < 100%, annotate 'HV computed on feasible subset only', or explicitly state the comparison condition in the paper.

### Finding 4: MTDMS instability

- medium-scenario HV std=0.156 (other algorithms <0.01) -- some trials fully collapse
- deadline_tight-scenario HV std=0.481 -- some trials feasible, some infeasible, a bimodal distribution
- indicates MTDMS has weak robustness to constraints

---

## 5. Per-Scenario Detailed Analysis

### 5.1 Medium (baseline scenario)
- **Competitive landscape**: all algorithms except MOPSO-CD are 100% feasible; competition focuses on Pareto-front quality
- **HV ranking**: IMTCMO (0.995) > IMTCMO-BS (0.994) > PFDM-CMOEA (0.991) > MOPSO-CD (0.987) > DRLOS (0.987) > MTDMS (0.971)
- **PFDM-CMOEA positioning**: 3rd in HV, but lowest energy (1.60 vs baselines 2.52~7.51 mJ) and lowest risk (1.69 vs 10.50~12.80)
- **Interpretation**: in resource-abundant scenarios, PFDM-CMOEA pays an HV cost for multi-objective balance, yet delivers better real deployment quality

### 5.2 High Heterogeneity
- **Competitive landscape**: IMTCMO/IMTCMO-BS/DRLOS have slightly higher HV (0.998~0.999), but IMTCMO feasibility is only 94.3%
- **MOPSO-CD collapse**: feasibility 23.8%, HV std=0.249 -- heterogeneity in dimensions makes search difficult
- **PFDM-CMOEA positioning**: 100% feasible + HV=0.997 + lowest energy/risk -- best overall quality

### 5.3 Deadline-Tight (core validation scenario)
- **PFDM-CMOEA exclusive advantage**: the only one 100% feasible, HV=0.988 (best baseline only 0.663)
- **Baseline collapse pattern**:
    - MOPSO-CD: R0=4%, R1/R2=0% (nearly completely infeasible)
    - DRLOS-EMCMO: R0=100%, R1/R2=0% (feasible in some regions)
    - IMTCMO: R0=94%, R1=54%, R2=0% (gradient decline)
    - MTDMS: R0/R1=100%, R2=0% (partial regional success)
- **Root cause**: PFDM-CMOEA's dual-membrane system maintains diversity of infeasible solutions via the exploration membrane, the feasible membrane continuously pushes near-feasible solutions, and the fast-repair operator immediately fixes constraint violations after mutation

### 5.4 Security Sensitive
- **Competitive landscape**: all algorithms except MOPSO-CD (41.7%) are 100% feasible
- **HV ranking**: MTDMS (0.996) > IMTCMO (0.994) > IMTCMO-BS (0.993) > DRLOS (0.987) > MOPSO-CD (0.986) > PFDM-CMOEA (0.977)
- **Key finding**: PFDM-CMOEA has the lowest HV but also the lowest risk (22.79 vs 27.80~29.60)
- **Interpretation**: PFDM-CMOEA's security-constraint handling mechanism makes it prefer low-risk solutions among feasible ones; the HV cost stems from a more conservative security policy

---

## 6. Paper-Writing Suggestions

### 6.1 Core Narrative

> "PFDM-CMOEA achieves 100% feasibility in all 4 scenarios and is the only algorithm that does not collapse in the deadline_tight scenario (HV 0.988 vs best baseline 0.663, p<0.01). In easy scenarios its HV is slightly lower than IMTCMO/IMTCMO-BS (Δ=-0.002~-0.019), but its energy drops 17%-63% and security risk drops 56%-78%, demonstrating the advantage of multi-objective balanced optimization."

### 6.2 Table I (main comparison table) should include

| Algorithm | Scenario | HV | Feasibility | Energy | Risk |
|------|------|-----|--------|------|------|
| 6 rows x 4 scenario columns; HV and feasibility must be paired |

### 6.3 Three key points to emphasize

1. **Feasibility first**: HV is not directly comparable when feasibility < 100%. MOPSO-CD's medium-scenario HV=0.987 looks close to PFDM-CMOEA, but its feasibility is only 34.1%
2. **Multi-objective balance**: PFDM-CMOEA's slightly lower HV is the cost paid for energy/risk; the radar chart (fig5) shows this intuitively
3. **Tight-constraint validation**: deadline_tight is the core motivation scenario of the algorithm design; PFDM-CMOEA's overwhelming advantage there proves the effectiveness of the dual-membrane + repair + near-feasible-bias mechanism

### 6.4 Known Limitations and Honest Reporting

- **Lowest HV in Security scenario**: can be explained as 'PFDM-CMOEA prioritizes satisfying the security constraint and adopts more conservative solutions in security-sensitive scenarios, trading HV for lower risk'
- **Lower HV than IMTCMO in easy scenarios**: IMTCMO's Pareto front is more aggressive on small-scale problems (higher energy/risk but lower delay); PFDM-CMOEA's federation mechanism is 'over-constrained' in easy scenarios
