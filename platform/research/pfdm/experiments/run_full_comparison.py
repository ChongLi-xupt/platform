# -*- coding: utf-8 -*-
"""
Full comparison experiment runner (optimized)
- 6 algorithms x 4 scenarios x 10 repeats x 200 generations
- Incremental saving of intermediate results
- Supports resuming from checkpoints
"""

import sys
import os
import time
import json
import numpy as np

# Path setup
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, os.path.join(PROJECT_DIR, 'core'))
sys.path.insert(0, os.path.join(PROJECT_DIR, 'experiments'))

os.chdir(PROJECT_DIR)

from my_pfdm_cmoea3 import (
    PFDM_CMOEA_PlusPlus, ScenarioFactory, set_seed,
    build_prior_reference_points, build_prior_normalization_bounds
)
from comparison_algorithms import create_algorithm
from run_comparison import run_comparison_experiment

def main():
    algorithms = [
        "PFDM-CMOEA",
        "MOPSO-CD",
        "DRLOS-EMCMO",
        "IMTCMO",
        "IMTCMO-BS",
        "MTDMS"
    ]

    scenarios = [
        "medium",
        "high_heterogeneity",
        "deadline_tight",
        "security_sensitive"
    ]

    print("=" * 100)
    print("PFDM-CMOEA Full Comparison Experiment")
    print(f"Algorithms: {len(algorithms)} | Scenarios: {len(scenarios)} | Repeats: 10 | MaxGen: 200")
    print(f"Total runs: {len(algorithms) * len(scenarios) * 10}")
    print("=" * 100)

    total_start = time.time()

    for si, scenario in enumerate(scenarios):
        print(f"\n{'#'*100}")
        print(f"# Scenario {si+1}/{len(scenarios)}: {scenario}")
        print(f"# Elapsed: {time.time()-total_start:.0f}s")
        print(f"{'#'*100}")

        try:
            run_comparison_experiment(
                scenario_name=scenario,
                algorithms=algorithms,
                pop_size=80,
                max_generations=200,
                repeats=10,
                verbose=False  # less output, faster
            )
        except Exception as e:
            print(f"[ERROR] Scenario {scenario} failed: {e}")
            import traceback
            traceback.print_exc()

    total_elapsed = time.time() - total_start
    print(f"\n{'='*100}")
    print(f"All experiments completed in {total_elapsed:.0f}s ({total_elapsed/60:.1f} min)")
    print(f"{'='*100}")

    # Summarize results across all scenarios
    summarize_all_scenarios(scenarios)


def summarize_all_scenarios(scenarios):
    """Summarize experiment results across all scenarios"""
    print(f"\n{'='*120}")
    print("COMPREHENSIVE RESULTS SUMMARY (All Scenarios)")
    print(f"{'='*120}")

    all_data = {}

    for scenario in scenarios:
        json_path = os.path.join(PROJECT_DIR, "results", "comparison", f"{scenario}_results.json")
        if not os.path.exists(json_path):
            print(f"\n[{scenario}] No results found")
            continue

        with open(json_path, 'r', encoding='utf-8') as f:
            data = json.load(f)

        all_data[scenario] = data

        print(f"\n{'='*100}")
        print(f"Scenario: {scenario}")
        print(f"{'='*100}")
        print(f"{'Algorithm':<20} {'HV Mean':>12} {'HV Std':>12} {'Feasible%':>12} {'Delay':>12} {'Energy':>14} {'Risk':>10}")
        print("-" * 100)

        for algo_name, summaries in data.items():
            if not summaries:
                continue

            hv_vals = []
            feasible_vals = []
            delay_vals = []
            energy_vals = []
            risk_vals = []

            for summary in summaries:
                for rid, item in summary.items():
                    hv_vals.append(item.get('hv', 0))
                    feasible_vals.append(item.get('feasible_count', 0) / max(1, item.get('pop_size', 1)))
                    d = item.get('delay_mean')
                    e = item.get('energy_mean')
                    r = item.get('risk_mean')
                    if d is not None and not (isinstance(d, float) and np.isnan(d)):
                        delay_vals.append(d)
                    if e is not None and not (isinstance(e, float) and np.isnan(e)):
                        energy_vals.append(e)
                    if r is not None and not (isinstance(r, float) and np.isnan(r)):
                        risk_vals.append(r)

            hv_m = np.mean(hv_vals) if hv_vals else 0
            hv_s = np.std(hv_vals) if hv_vals else 0
            fe_m = np.mean(feasible_vals) if feasible_vals else 0
            d_m = np.mean(delay_vals) if delay_vals else 0
            e_m = np.mean(energy_vals) if energy_vals else 0
            r_m = np.mean(risk_vals) if risk_vals else 0

            print(f"{algo_name:<20} {hv_m:>12.6f} {hv_s:>12.6f} {fe_m*100:>11.2f}% {d_m:>12.4f} {e_m:>14.6f} {r_m:>10.4f}")

    # Save the summary
    summary_path = os.path.join(PROJECT_DIR, "results", "comparison", "all_scenarios_summary.json")
    with open(summary_path, 'w', encoding='utf-8') as f:
        json.dump(all_data, f, indent=2, ensure_ascii=False, default=str)
    print(f"\nComprehensive summary saved to {summary_path}")


if __name__ == "__main__":
    main()
