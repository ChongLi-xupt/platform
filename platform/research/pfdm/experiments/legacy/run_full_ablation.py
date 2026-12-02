# -*- coding: utf-8 -*-
"""
Full ablation experiment runner
- 6 ablation variants x 4 scenarios x 10 repeats x 200 generations
- Collects HV / feasibility / energy / delay / risk metrics
- Prior-based reference points (P0-2), consistent with the comparison experiment
- Incremental saving of intermediate results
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
    build_prior_reference_points, build_prior_normalization_bounds,
    unique_solutions, finite_array
)
from ablation_study import (
    AblationStudy, AblationVariant, ABLATION_CONFIGS
)

SCENARIOS = ["medium", "high_heterogeneity", "deadline_tight", "security_sensitive"]
MAX_GEN = 200
REPEATS = 10
POP_SIZE = 80


def collect_metrics_from_algo(algo, ref_points, global_min, global_max, use_pop_front=False):
    """Collect multi-dimensional metrics from an algorithm instance"""
    # Mimic the comparison experiment: assign the feasible membrane to populations
    if not use_pop_front:
        saved_fm = {rid: [x.copy() for x in algo.feasible_membrane.get(rid, [])] for rid in algo.region_ids}
        saved_pop = {rid: [x.copy() for x in algo.populations.get(rid, [])] for rid in algo.region_ids}
        for rid in algo.region_ids:
            algo.populations[rid] = [x.copy() for x in algo.feasible_membrane.get(rid, [])]

    summary = algo.summarize(
        ref_points=ref_points,
        use_population_front=use_pop_front,
        global_min=global_min,
        global_max=global_max
    )

    if not use_pop_front:
        for rid in algo.region_ids:
            algo.populations[rid] = saved_pop[rid]
            algo.feasible_membrane[rid] = saved_fm[rid]

    hv_vals = []
    feasible_vals = []
    delay_vals = []
    energy_vals = []
    risk_vals = []

    for rid, item in summary.items():
        hv_vals.append(item.get('hv', 0.0))
        pop_size = max(1, item.get('pop_size', 1))
        feasible_count = item.get('feasible_count', 0)
        feasible_vals.append(feasible_count / pop_size)

        d = item.get('delay_mean')
        e = item.get('energy_mean')
        r = item.get('risk_mean')
        if d is not None and not (isinstance(d, float) and np.isnan(d)):
            delay_vals.append(d)
        if e is not None and not (isinstance(e, float) and np.isnan(e)):
            energy_vals.append(e)
        if r is not None and not (isinstance(r, float) and np.isnan(r)):
            risk_vals.append(r)

    return {
        'hv': float(np.mean(hv_vals)) if hv_vals else 0.0,
        'hv_std': float(np.std(hv_vals)) if hv_vals else 0.0,
        'feasible_ratio': float(np.mean(feasible_vals)) if feasible_vals else 0.0,
        'delay': float(np.mean(delay_vals)) if delay_vals else 0.0,
        'energy': float(np.mean(energy_vals)) if energy_vals else 0.0,
        'risk': float(np.mean(risk_vals)) if risk_vals else 0.0,
    }


def run_scenario_ablation(scenario_name):
    """Run the full ablation experiment for one scenario"""
    print(f"\n{'#'*100}")
    print(f"# Scenario: {scenario_name} | MaxGen={MAX_GEN} | Repeats={REPEATS}")
    print(f"{'#'*100}")

    configs = getattr(ScenarioFactory, scenario_name)()

    # P0-2: prior-based (algorithm-independent) reference points
    ref_points = build_prior_reference_points(configs)
    norm_bounds = build_prior_normalization_bounds(configs)

    all_ideals = np.array([norm_bounds[rid][0] for rid in norm_bounds])
    all_nadirs = np.array([norm_bounds[rid][1] for rid in norm_bounds])
    global_min = np.min(all_ideals, axis=0)
    global_max = np.max(all_nadirs, axis=0)

    print(f"Prior-based global min: {global_min}")
    print(f"Prior-based global max: {global_max}")

    variants = list(AblationVariant)
    results = {}

    for vi, variant in enumerate(variants):
        vname = ABLATION_CONFIGS[variant]['name']
        print(f"\n{'='*80}")
        print(f"[{vi+1}/{len(variants)}] Variant: {variant.value} - {vname}")
        print(f"{'='*80}")

        trial_metrics = []

        for trial in range(REPEATS):
            set_seed(42 + trial)
            print(f"  Trial {trial+1}/{REPEATS}...", end=" ")

            # Create the variant algorithm instance
            # Seed fix: pass externally built configs so AblationStudy.__init__ does not
            # call ScenarioFactory again (its fixed set_seed would override the trial seed)
            study = AblationStudy(
                scenario_name=scenario_name,
                pop_size=POP_SIZE,
                max_generations=MAX_GEN,
                repeats=1,
                verbose=False,
                output_dir="ablation_results",
                configs=configs
            )
            algo = study._create_variant(variant)

            t0 = time.time()
            fronts = algo.run()
            runtime = time.time() - t0

            # Collect multi-dimensional metrics
            use_pop_front = variant in [AblationVariant.NO_DUAL_MEMBRANE, AblationVariant.NO_REPAIR]
            metrics = collect_metrics_from_algo(algo, ref_points, global_min, global_max, use_pop_front)
            metrics['runtime'] = runtime
            trial_metrics.append(metrics)

            print(f"HV={metrics['hv']:.6f}, Feas={metrics['feasible_ratio']:.2%}, "
                  f"E={metrics['energy']:.6f}, R={metrics['risk']:.4f}, T={runtime:.1f}s")

        # Aggregate statistics
        agg = {
            'variant': variant.value,
            'name': vname,
            'description': ABLATION_CONFIGS[variant]['description'],
            'hv_mean': float(np.mean([m['hv'] for m in trial_metrics])),
            'hv_std': float(np.std([m['hv'] for m in trial_metrics])),
            'feasible_ratio_mean': float(np.mean([m['feasible_ratio'] for m in trial_metrics])),
            'feasible_ratio_std': float(np.std([m['feasible_ratio'] for m in trial_metrics])),
            'delay_mean': float(np.mean([m['delay'] for m in trial_metrics])),
            'delay_std': float(np.std([m['delay'] for m in trial_metrics])),
            'energy_mean': float(np.mean([m['energy'] for m in trial_metrics])),
            'energy_std': float(np.std([m['energy'] for m in trial_metrics])),
            'risk_mean': float(np.mean([m['risk'] for m in trial_metrics])),
            'risk_std': float(np.std([m['risk'] for m in trial_metrics])),
            'runtime_mean': float(np.mean([m['runtime'] for m in trial_metrics])),
            'trial_details': trial_metrics,
        }
        results[variant.value] = agg

        print(f"\n  >> {vname}: HV={agg['hv_mean']:.6f}±{agg['hv_std']:.6f}, "
              f"Feas={agg['feasible_ratio_mean']:.2%}±{agg['feasible_ratio_std']:.2%}, "
              f"Energy={agg['energy_mean']:.6f}, Risk={agg['risk_mean']:.4f}")

    # Save results
    output_dir = os.path.join(PROJECT_DIR, "ablation_results")
    os.makedirs(output_dir, exist_ok=True)
    json_path = os.path.join(output_dir, f"ablation_{scenario_name}_200gen_10rep.json")
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(results, f, indent=2, ensure_ascii=False, default=str)
    print(f"\nResults saved to {json_path}")

    return results


def print_scenario_summary(scenario_name, results):
    """Print the scenario summary table"""
    print(f"\n{'='*120}")
    print(f"Ablation Summary: {scenario_name}")
    print(f"{'='*120}")
    print(f"{'Variant':<30} {'HV Mean':>12} {'Feasible%':>12} {'Delay':>12} {'Energy':>14} {'Risk':>10}")
    print("-" * 120)

    for vkey, r in results.items():
        print(f"{r['name']:<30} "
              f"{r['hv_mean']:>12.6f} "
              f"{r['feasible_ratio_mean']*100:>11.2f}% "
              f"{r['delay_mean']:>12.4f} "
              f"{r['energy_mean']:>14.6f} "
              f"{r['risk_mean']:>10.4f}")
    print("-" * 120)


def main():
    print("=" * 100)
    print("PFDM-CMOEA Full Ablation Experiment (200 gen × 10 repeats)")
    print(f"Variants: {len(AblationVariant)} | Scenarios: {len(SCENARIOS)} | Repeats: {REPEATS}")
    print(f"Total runs: {len(AblationVariant) * len(SCENARIOS) * REPEATS}")
    print("=" * 100)

    total_start = time.time()
    all_results = {}

    for si, scenario in enumerate(SCENARIOS):
        print(f"\n{'#'*100}")
        print(f"# Scenario {si+1}/{len(SCENARIOS)}: {scenario}")
        print(f"# Elapsed: {time.time()-total_start:.0f}s")
        print(f"{'#'*100}")

        try:
            results = run_scenario_ablation(scenario)
            all_results[scenario] = results
            print_scenario_summary(scenario, results)
        except Exception as e:
            print(f"[ERROR] Scenario {scenario} failed: {e}")
            import traceback
            traceback.print_exc()

    total_elapsed = time.time() - total_start
    print(f"\n{'='*100}")
    print(f"All ablation experiments completed in {total_elapsed:.0f}s ({total_elapsed/60:.1f} min)")
    print(f"{'='*100}")

    # Save the summary
    summary_path = os.path.join(PROJECT_DIR, "ablation_results", "all_scenarios_ablation_summary.json")
    with open(summary_path, 'w', encoding='utf-8') as f:
        json.dump(all_results, f, indent=2, ensure_ascii=False, default=str)
    print(f"Comprehensive summary saved to {summary_path}")


if __name__ == "__main__":
    main()
