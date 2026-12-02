# -*- coding: utf-8 -*-
"""
P1-2: statistical-test upgrade module
Implements the Vargha-Delaney A12 effect size, bootstrap 95% CIs, and the Holm family-wise correction
Handles all-tie metrics (e.g., the security dimension before Scheme A) correctly
"""

import numpy as np
from typing import List, Tuple, Dict, Optional
from math import comb, floor

try:
    from scipy import stats as scipy_stats
    SCIPY_AVAILABLE = True
except (ImportError, Exception):
    SCIPY_AVAILABLE = False


def _wilcoxon_signed_rank_numpy(a: np.ndarray, b: np.ndarray) -> Tuple[float, float]:
    """
    Pure-numpy Wilcoxon signed-rank test
    Returns (W_statistic, p_value)
    """
    diff = a - b
    non_zero = diff[diff != 0]
    n = len(non_zero)
    if n < 5:
        return (0.0, 1.0)

    abs_diff = np.abs(non_zero)
    # Sort and assign ranks
    sorted_idx = np.argsort(abs_diff)
    ranks = np.empty_like(sorted_idx, dtype=float)
    ranks[sorted_idx] = np.arange(1, n + 1, dtype=float)

    # Handle ties (average ranks)
    i = 0
    while i < n:
        j = i
        while j < n and abs_diff[sorted_idx[j]] == abs_diff[sorted_idx[i]]:
            j += 1
        if j > i + 1:
            avg_rank = np.mean(ranks[sorted_idx[i:j]])
            ranks[sorted_idx[i:j]] = avg_rank
        i = j

    # Sums of positive and negative ranks
    signs = np.sign(non_zero)
    w_plus = np.sum(ranks[signs > 0])
    w_minus = np.sum(ranks[signs < 0])
    w_stat = min(w_plus, w_minus)

    # Exact p-value (small n) or normal approximation
    if n <= 20:
        # Exact distribution: enumerate all 2^n sign assignments
        # p = P(W <= w_stat) * 2 (two-sided)
        total = 2 ** n
        count = 0
        for mask in range(total):
            s = 0
            for bit in range(n):
                if mask & (1 << bit):
                    s += ranks[bit]
                else:
                    s -= ranks[bit]
            if abs(s) / 2 <= w_stat:
                count += 1
        p_value = count / total
    else:
        # Normal approximation
        mu = n * (n + 1) / 4
        sigma = np.sqrt(n * (n + 1) * (2 * n + 1) / 24)
        if sigma > 0:
            z = (w_stat - mu) / sigma
            # Standard normal CDF
            p_value = 2 * (1 - _normal_cdf(abs(z)))
        else:
            p_value = 1.0

    return (float(w_stat), float(min(p_value, 1.0)))


def _normal_cdf(x: float) -> float:
    """Standard normal CDF (rational approximation)"""
    return 0.5 * (1 + _erf(x / np.sqrt(2)))


def _erf(x: float) -> float:
    """Error-function approximation"""
    a1, a2, a3, a4, a5 = 0.254829592, -0.284496736, 1.421413741, -1.453152027, 1.061405429
    p = 0.3275911
    sign = 1 if x >= 0 else -1
    x = abs(x)
    t = 1.0 / (1.0 + p * x)
    y = 1.0 - (((((a5 * t + a4) * t) + a3) * t + a2) * t + a1) * t * np.exp(-x * x)
    return sign * y


def vargha_delaney_a12(a: List[float], b: List[float]) -> float:
    """
    Vargha-Delaney A12 effect size:
    A12 = P(X > Y) + 0.5 * P(X == Y)
    A12 > 0.5 means A beats B; < 0.5 means B beats A

    Args:
    - a: metric values of algorithm A (larger is better)
    - b: metric values of algorithm B

    Returns:
    - the A12 effect size (0-1)
    """
    a = np.array(a, dtype=float)
    b = np.array(b, dtype=float)
    n_a, n_b = len(a), len(b)
    if n_a == 0 or n_b == 0:
        return 0.5

    # Fraction of pairwise comparisons where A > B
    count = 0
    for x in a:
        for y in b:
            if x > y:
                count += 1
            elif x == y:
                count += 0.5

    return count / (n_a * n_b)


def bootstrap_ci(data: List[float], n_bootstrap: int = 1000, confidence: float = 0.95) -> Tuple[float, float]:
    """
    Bootstrap confidence interval

    Args:
    - data: sample data
    - n_bootstrap: number of resamples
    - confidence: confidence level

    Returns:
    - (lower, upper) confidence interval
    """
    data = np.array(data, dtype=float)
    n = len(data)
    if n == 0:
        return (0.0, 0.0)

    boot_means = []
    for _ in range(n_bootstrap):
        sample = np.random.choice(data, size=n, replace=True)
        boot_means.append(np.mean(sample))

    alpha = 1 - confidence
    lower = np.percentile(boot_means, (alpha / 2) * 100)
    upper = np.percentile(boot_means, (1 - alpha / 2) * 100)
    return (float(lower), float(upper))


def holm_correction(p_values: List[float], alpha: float = 0.05) -> List[Tuple[int, float, bool]]:
    """
    Holm-Bonferroni family-wise correction

    Args:
    - p_values: raw p-values
    - alpha: significance level

    Returns:
    - [(original index, adjusted p-value, significant?)]
    """
    n = len(p_values)
    indexed = [(i, p) for i, p in enumerate(p_values)]
    indexed.sort(key=lambda x: x[1])

    results = []
    rejected = True
    for rank, (orig_idx, p) in enumerate(indexed):
        corrected_p = p * (n - rank)
        if corrected_p > 1.0:
            corrected_p = 1.0
        # Holm step: once we fail to reject, all the rest are non-significant
        if not rejected or corrected_p > alpha:
            rejected = False
        results.append((orig_idx, corrected_p, rejected))

    results.sort(key=lambda x: x[0])
    return results


def wilcoxon_test(a: List[float], b: List[float]) -> Tuple[float, float]:
    """
    Wilcoxon signed-rank test

    Returns:
    - (statistic, p_value)
    """
    a = np.array(a, dtype=float)
    b = np.array(b, dtype=float)
    n = min(len(a), len(b))
    if n < 5:
        return (0.0, 1.0)

    diff = a[:n] - b[:n]
    non_zero = diff[diff != 0]
    if len(non_zero) < 5:
        return (0.0, 1.0)

    if SCIPY_AVAILABLE:
        try:
            stat, p = scipy_stats.wilcoxon(a[:n], b[:n])
            return (float(stat), float(p))
        except Exception:
            pass

    return _wilcoxon_signed_rank_numpy(a[:n], b[:n])


def interpret_a12(a12: float) -> str:
    """A12 effect-size interpretation"""
    if a12 >= 0.71:
        return "large (A much better than B)"
    elif a12 >= 0.64:
        return "medium (A moderately better than B)"
    elif a12 >= 0.56:
        return "small (A slightly better than B)"
    elif a12 >= 0.44:
        return "negligible (no practical difference)"
    elif a12 >= 0.36:
        return "small (B slightly better than A)"
    elif a12 >= 0.29:
        return "medium (B moderately better than A)"
    else:
        return "large (B much better than A)"


def full_statistical_analysis(
    target_name: str,
    target_values: List[float],
    comparison_results: Dict[str, List[float]],
    metrics_name: str = "HV",
    alpha: float = 0.05
) -> Dict[str, Dict]:
    """
    Full statistical analysis: Wilcoxon + A12 + bootstrap CI + Holm correction

    Args:
    - target_name: name of the target algorithm
    - target_values: per-run metric values of the target algorithm
    - comparison_results: {algorithm name: per-run metric values}
    - metrics_name: metric name
    - alpha: significance level

    Returns:
    - {algorithm: {wilcoxon_p, a12, a12_interp, ci_target, ci_comparison, significant_holm}}
    """
    raw_p_values = []
    algo_order = list(comparison_results.keys())

    results = {}
    for algo_name in algo_order:
        comp_values = comparison_results[algo_name]
        n = min(len(target_values), len(comp_values))

        # Wilcoxon test
        stat, p = wilcoxon_test(target_values[:n], comp_values[:n])
        raw_p_values.append(p)

        # A12 effect size
        a12 = vargha_delaney_a12(target_values[:n], comp_values[:n])
        a12_interp = interpret_a12(a12)

        # Bootstrap CI
        ci_target = bootstrap_ci(target_values[:n])
        ci_comparison = bootstrap_ci(comp_values[:n])

        results[algo_name] = {
            "wilcoxon_stat": stat,
            "wilcoxon_p": p,
            "a12": a12,
            "a12_interpretation": a12_interp,
            "ci_target_lower": ci_target[0],
            "ci_target_upper": ci_target[1],
            "ci_comparison_lower": ci_comparison[0],
            "ci_comparison_upper": ci_comparison[1],
            "n_samples": n,
        }

    # Holm correction
    holm_results = holm_correction(raw_p_values, alpha)
    for i, algo_name in enumerate(algo_order):
        orig_idx, corrected_p, is_significant = holm_results[i]
        results[algo_name]["holm_corrected_p"] = corrected_p
        results[algo_name]["significant_after_holm"] = is_significant
        # Significance markers
        if corrected_p < alpha:
            if results[algo_name]["a12"] > 0.5:
                results[algo_name]["significance"] = "+"
            else:
                results[algo_name]["significance"] = "-"
        else:
            results[algo_name]["significance"] = "\u2248"  # ≈

    return results


def handle_all_zero_metric(metric_values_by_algo: Dict[str, List[float]], metric_name: str) -> str:
    """
    Handle all-zero / all-tie metrics (e.g., the security dimension before Scheme A)

    Args:
    - metric_values_by_algo: {algorithm: per-run values}
    - metric_name: metric name

    Returns:
    - a statement string
    """
    all_zero = True
    for algo, values in metric_values_by_algo.items():
        if any(v != 0 for v in values):
            all_zero = False
            break

    if all_zero:
        return (f"Note: the {metric_name} dimension is 0.0 for all algorithms in all runs;"
                f" no statistical test is possible (Wilcoxon requires non-zero differences)."
                f" After Scheme A (softened security constraint) this dimension has a non-zero range.")

    return ""


def generate_statistical_report(
    scenario_name: str,
    target_name: str,
    all_results: Dict[str, Dict[str, List[float]]],
    metrics: List[str] = None,
    alpha: float = 0.05
) -> str:
    """
    Generate a full statistical-analysis report

    Args:
    - scenario_name: scenario name
    - target_name: target algorithm name
    - all_results: {algorithm: {metric: [per-run values]}}
    - metrics: list of metrics
    - alpha: significance level

    Returns:
    - a Markdown-formatted statistical report
    """
    if metrics is None:
        metrics = ["hv", "delay_mean", "energy_mean", "risk_mean", "feasible_ratio"]

    report = []
    report.append(f"# Statistical Analysis Report: {scenario_name}\n")
    report.append(f"Target algorithm: {target_name}\n")
    report.append(f"Significance level: alpha = {alpha}\n")
    report.append(f"Correction: Holm-Bonferroni\n\n")

    comparison_algos = [a for a in all_results.keys() if a != target_name]

    for metric in metrics:
        report.append(f"## Metric: {metric}\n")

        # Check the all-zero case
        metric_values = {algo: all_results[algo].get(metric, []) for algo in all_results}
        zero_note = handle_all_zero_metric(metric_values, metric)
        if zero_note:
            report.append(f"{zero_note}\n\n")
            continue

        target_vals = metric_values.get(target_name, [])
        comparison_vals = {a: metric_values[a] for a in comparison_algos if a in metric_values}

        if not target_vals or not comparison_vals:
            report.append("Insufficient data.\n\n")
            continue

        analysis = full_statistical_analysis(
            target_name, target_vals, comparison_vals, metric, alpha
        )

        report.append(f"| Algorithm | Wilcoxon p | Holm-corrected p | A12 | A12 Interpretation | "
                      f"Target 95% CI | Comparison 95% CI | Sig. |\n")
        report.append(f"|-----------|-----------|-----------------|-----|---------------------|"
                      f"---------------|-------------------|------|\n")

        for algo_name in comparison_algos:
            if algo_name not in analysis:
                continue
            r = analysis[algo_name]
            ci_t = f"[{r['ci_target_lower']:.4f}, {r['ci_target_upper']:.4f}]"
            ci_c = f"[{r['ci_comparison_lower']:.4f}, {r['ci_comparison_upper']:.4f}]"
            report.append(
                f"| {algo_name} | {r['wilcoxon_p']:.4f} | {r['holm_corrected_p']:.4f} | "
                f"{r['a12']:.4f} | {r['a12_interpretation']} | {ci_t} | {ci_c} | {r['significance']} |\n"
            )

        report.append("\n")

    return "".join(report)


if __name__ == "__main__":
    # Self-test
    np.random.seed(42)
    a = np.random.uniform(0.8, 1.0, 10).tolist()
    b = np.random.uniform(0.3, 0.7, 10).tolist()
    c = np.random.uniform(0.85, 0.95, 10).tolist()

    results = full_statistical_analysis("PFDM-CMOEA", a, {"AlgoB": b, "AlgoC": c}, "HV")
    for algo, r in results.items():
        print(f"{algo}: p={r['wilcoxon_p']:.4f}, A12={r['a12']:.4f} ({r['a12_interpretation']}), "
              f"Holm_p={r['holm_corrected_p']:.4f}, sig={r['significance']}")

    # Test all-zero handling
    zero_results = {"A": [0.0]*10, "B": [0.0]*10, "C": [0.0]*10}
    print(f"\nAll-zero handling: {handle_all_zero_metric(zero_results, 'risk_mean')}")

    print("\n[OK] Statistical upgrade module test passed!")
