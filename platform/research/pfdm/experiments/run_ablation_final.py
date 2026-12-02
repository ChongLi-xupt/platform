# -*- coding: utf-8 -*-
"""
Final complete ablation study (with A5 fix + early-convergence metrics)
- 6 ablation variants x 4 scenarios x 10 repeats x 200 generations
- Usage (supports parallel sharding): python run_ablation_final.py <scenario> <start:end>
  e.g.: python run_ablation_final.py medium 0:3   # run variants 0-2
      python run_ablation_final.py medium 3:6   # run variants 3-5
- Each shard is saved independently: results/ablation/ablation_{scenario}_v{start}_{end}.json
- Metrics: terminal HV / feasibility rate / delay / energy / risk + HV@gen10/25/50/100 + TT90 + first-feasible generation + per-generation curves
"""

import sys
import os
import time
import json
import numpy as np

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, os.path.join(PROJECT_DIR, 'core'))
sys.path.insert(0, os.path.join(PROJECT_DIR, 'experiments'))

os.chdir(PROJECT_DIR)

from my_pfdm_cmoea3 import (
    PFDM_CMOEA_PlusPlus, ScenarioFactory, set_seed,
    build_prior_reference_points, build_prior_normalization_bounds,
)
from ablation_study import AblationStudy, AblationVariant, ABLATION_CONFIGS
from run_ablation_50gen import collect_metrics_from_algo

SCENARIOS = [
    "medium", "high_heterogeneity", "deadline_tight",
    "security_sensitive",
]
MAX_GEN = 200
REPEATS = 10
POP_SIZE = 80
GEN_CHECKPOINTS = (10, 25, 50, 100)


def extract_history_metrics(algo, gen_checkpoints=GEN_CHECKPOINTS):
    """Extract early-convergence metrics from algo.history (cross-region averaged)"""
    rids = algo.region_ids
    nd_curves = {rid: list(algo.history[rid]["nd_hv"]) for rid in rids}
    fr_curves = {rid: list(algo.history[rid]["feasible_ratio"]) for rid in rids}

    tt90s, first_feas = [], []
    for rid in rids:
        curve = nd_curves[rid]
        final = curve[-1] if curve else 0.0
        tt90 = None
        for g, v in enumerate(curve):
            if final > 1e-12 and v >= 0.90 * final:
                tt90 = g + 1
                break
        tt90s.append(tt90 if tt90 is not None else (len(curve) + 1))

        ff = None
        for g, v in enumerate(fr_curves[rid]):
            if v > 0:
                ff = g + 1
                break
        first_feas.append(ff if ff is not None else (len(fr_curves[rid]) + 1))

    L = min(len(nd_curves[rid]) for rid in rids)
    mean_nd = [float(np.mean([nd_curves[rid][g] for rid in rids])) for g in range(L)]
    mean_fr = [float(np.mean([fr_curves[rid][g] for rid in rids])) for g in range(L)]

    hv_at = {}
    for g in gen_checkpoints:
        idx = min(g, L) - 1
        hv_at[g] = mean_nd[idx] if idx >= 0 else 0.0

    return {
        "nd_hv_curve": mean_nd,
        "feasible_curve": mean_fr,
        "hv_at": hv_at,
        "tt90_mean": float(np.mean(tt90s)),
        "first_feasible_gen_mean": float(np.mean(first_feas)),
    }


def run_slice(scenario_name, v_start, v_end):
    """Run the specified variant slice for one scenario"""
    print(f"\n{'#'*100}")
    print(f"# Scenario: {scenario_name} | Variants [{v_start}:{v_end}] | "
          f"MaxGen={MAX_GEN} | Repeats={REPEATS}")
    print(f"{'#'*100}", flush=True)

    configs = getattr(ScenarioFactory, scenario_name)()
    ref_points = build_prior_reference_points(configs)
    norm_bounds = build_prior_normalization_bounds(configs)
    all_ideals = np.array([norm_bounds[rid][0] for rid in norm_bounds])
    all_nadirs = np.array([norm_bounds[rid][1] for rid in norm_bounds])
    global_min = np.min(all_ideals, axis=0)
    global_max = np.max(all_nadirs, axis=0)

    variants = list(AblationVariant)[v_start:v_end]
    results = {}
    t_slice = time.time()

    for vi, variant in enumerate(variants):
        vname = ABLATION_CONFIGS[variant]['name']
        print(f"\n[{vi+1}/{len(variants)}] Variant: {variant.value} - {vname}", flush=True)

        trial_metrics = []
        trial_histories = []

        for trial in range(REPEATS):
            set_seed(42 + trial)
            print(f"  Trial {trial+1}/{REPEATS}...", end=" ", flush=True)

            # Seed fix: configs passed from outside to prevent AblationStudy from overwriting trial seeds
            study = AblationStudy(
                scenario_name=scenario_name,
                pop_size=POP_SIZE,
                max_generations=MAX_GEN,
                repeats=1,
                verbose=False,
                output_dir="results/ablation",
                configs=configs
            )
            algo = study._create_variant(variant)

            t0 = time.time()
            algo.run()
            runtime = time.time() - t0

            use_pop_front = variant in [AblationVariant.NO_DUAL_MEMBRANE,
                                        AblationVariant.NO_REPAIR]
            metrics = collect_metrics_from_algo(
                algo, ref_points, global_min, global_max, use_pop_front)
            metrics['runtime'] = runtime

            hist = extract_history_metrics(algo)
            trial_histories.append(hist)
            metrics['tt90'] = hist['tt90_mean']
            metrics['first_feasible_gen'] = hist['first_feasible_gen_mean']
            metrics['hv_at'] = hist['hv_at']
            trial_metrics.append(metrics)

            print(f"HV={metrics['hv']:.4f}, Feas={metrics['feasible_ratio']:.1%}, "
                  f"HV@50={hist['hv_at'][50]:.4f}, TT90={hist['tt90_mean']:.0f}, "
                  f"FF={hist['first_feasible_gen_mean']:.0f}, T={runtime:.0f}s", flush=True)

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
            'tt90_mean': float(np.mean([m['tt90'] for m in trial_metrics])),
            'tt90_std': float(np.std([m['tt90'] for m in trial_metrics])),
            'first_feasible_gen_mean': float(np.mean([m['first_feasible_gen'] for m in trial_metrics])),
            'hv_at': {
                g: {
                    'mean': float(np.mean([m['hv_at'][g] for m in trial_metrics])),
                    'std': float(np.std([m['hv_at'][g] for m in trial_metrics])),
                }
                for g in GEN_CHECKPOINTS
            },
            'nd_hv_curves': [h['nd_hv_curve'] for h in trial_histories],
            'feasible_curves': [h['feasible_curve'] for h in trial_histories],
            'trial_details': [
                {k: v for k, v in m.items() if k != 'hv_at'} for m in trial_metrics
            ],
        }
        results[variant.value] = agg

        print(f"\n  >> {vname}: HV={agg['hv_mean']:.4f}±{agg['hv_std']:.4f}, "
              f"Feas={agg['feasible_ratio_mean']:.1%}, TT90={agg['tt90_mean']:.1f}, "
              f"HV@50={agg['hv_at'][50]['mean']:.4f}", flush=True)

        # Incremental save: write to disk immediately after each variant completes
        out_dir = os.path.join(PROJECT_DIR, "results", "ablation")
        os.makedirs(out_dir, exist_ok=True)
        part_path = os.path.join(out_dir,
                                 f"ablation_{scenario_name}_v{v_start}_{v_end}.json")
        merged = {}
        if os.path.exists(part_path):
            try:
                with open(part_path, encoding='utf-8') as f:
                    merged = json.load(f)
            except Exception:
                merged = {}
        merged.update(results)
        with open(part_path, 'w', encoding='utf-8') as f:
            json.dump(merged, f, indent=2, ensure_ascii=False, default=str)

    print(f"\nSlice done in {(time.time()-t_slice)/60:.1f} min")


if __name__ == "__main__":
    if os.environ.get("ABLATION_SMOKE") == "1":
        MAX_GEN = 3
        REPEATS = 1

    scen = sys.argv[1] if len(sys.argv) > 1 else SCENARIOS[0]
    if len(sys.argv) > 2:
        a, b = sys.argv[2].split(":")
        v_start, v_end = int(a), int(b)
    else:
        v_start, v_end = 0, len(list(AblationVariant))
    run_slice(scen, v_start, v_end)
