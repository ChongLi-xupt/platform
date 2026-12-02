# -*- coding: utf-8 -*-
"""
Parameter sensitivity analysis script (with mode selection)
Used to analyze the effect of each PFDM-CMOEA parameter on performance
Provides full mode and fast mode
HV computation consistent with the comparison experiment: global normalization + fair reference point + feasible-membrane front
"""

import time
import numpy as np
import matplotlib.pyplot as plt
import sys
import os

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'core'))
from my_pfdm_cmoea3 import PFDM_CMOEA_PlusPlus, ScenarioFactory, set_seed, finite_array

# Path setup (absolute, so the script works regardless of the current working directory)
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)


def run_sensitivity_analysis(param_name, param_values, scenario_name="medium", repeats=5, max_generations=50):
    """
    Single-parameter sensitivity analysis (HV computation consistent with the comparison experiment)
    
    Parameters:
    - param_name: parameter name
    - param_values: list of parameter values
    - scenario_name: scenario name
    - repeats: number of repeats
    - max_generations: maximum number of generations
    
    Returns:
    - dictionary of performance results across parameter values
    """
    print(f"\n{'='*80}")
    print(f"Running sensitivity analysis for {param_name}")
    print(f"Scenario: {scenario_name}")
    print(f"{'='*80}")
    
    if hasattr(ScenarioFactory, scenario_name):
        configs = getattr(ScenarioFactory, scenario_name)()
    else:
        raise ValueError(f"Scenario {scenario_name} not found")
    
    all_algo_fronts = {}
    all_results = {}
    all_runtimes = {}
    
    for value in param_values:
        print(f"\nTesting {param_name} = {value}")
        
        algo_fronts = []
        runtimes = []
        
        for i in range(repeats):
            set_seed(42 + i)
            
            algo = PFDM_CMOEA_PlusPlus(
                region_configs=configs,
                pop_size=80,
                max_generations=max_generations,
                total_membrane_capacity=80,
                repair_prob=0.35,
                base_federated_interval=6,
                elite_injection_ratio=0.08,
                near_feasible_threshold_ratio=0.20,
                similarity_threshold=0.50,
                ref_divisions=6,
                verbose=False
            )
            
            if hasattr(algo, param_name):
                setattr(algo, param_name, value)
            else:
                print(f"Warning: Parameter {param_name} not found in PFDM_CMOEA_PlusPlus")
                continue
            
            start = time.time()
            algo.run()
            runtimes.append(time.time() - start)
            
            algo_fronts.append(algo.feasible_membrane)
        
        all_algo_fronts[value] = algo_fronts
        all_results[value] = algo_fronts
        all_runtimes[value] = runtimes
    
    print(f"\n{'='*80}")
    print("Building fair reference points (same as comparison experiment)")
    print(f"{'='*80}")
    
    combined_fronts = {}
    for value, algo_fronts in all_algo_fronts.items():
        for i, fronts in enumerate(algo_fronts):
            key = f"{param_name}_{value}_{i}"
            combined_fronts[key] = fronts
    
    ref_points = build_fair_reference_points(combined_fronts)
    
    print(f"\n{'='*80}")
    print("Collecting all objectives for global normalization")
    print(f"{'='*80}")
    
    all_objectives = []
    for value, algo_fronts in all_algo_fronts.items():
        for fronts in algo_fronts:
            for rid, solutions in fronts.items():
                for sol in solutions:
                    if sol.is_feasible and sol.objectives is not None and finite_array(sol.objectives):
                        all_objectives.append(sol.objectives)
    
    if all_objectives:
        all_objs_array = np.array(all_objectives)
        global_min = np.min(all_objs_array, axis=0)
        global_max = np.max(all_objs_array, axis=0)
        global_range = global_max - global_min
        global_range[global_range < 1e-12] = 1.0
    else:
        global_min = np.array([0.0, 0.0, 0.0])
        global_max = np.array([1.0, 1.0, 1.0])
        global_range = np.array([1.0, 1.0, 1.0])
    
    print(f"Global min: {global_min}")
    print(f"Global max: {global_max}")
    
    results = {}
    
    for value in param_values:
        algo_fronts = all_algo_fronts[value]
        runtimes = all_runtimes[value]
        
        hvs = []
        feasible_ratios = []
        
        for fronts in algo_fronts:
            algo = PFDM_CMOEA_PlusPlus(
                region_configs=configs,
                pop_size=80,
                max_generations=max_generations
            )
            algo.feasible_membrane = fronts
            algo.populations = fronts
            algo.region_ids = sorted(fronts.keys()) if fronts else []
            
            summary = algo.summarize(ref_points=ref_points, use_population_front=False,
                                    global_min=global_min, global_max=global_max)
            
            avg_hv = np.mean([s['hv'] for s in summary.values()])
            avg_feasible_ratio = np.mean([s['feasible_count']/max(1, s['front_size']) for s in summary.values()])
            hvs.append(avg_hv)
            feasible_ratios.append(avg_feasible_ratio)
        
        results[value] = {
            'hv_mean': float(np.mean(hvs)),
            'hv_std': float(np.std(hvs)),
            'feasible_ratio_mean': float(np.mean(feasible_ratios)),
            'feasible_ratio_std': float(np.std(feasible_ratios)),
            'runtime_mean': float(np.mean(runtimes)),
            'runtime_std': float(np.std(runtimes))
        }
        
        print(f"\n{param_name} = {value}:")
        print(f"  HV={results[value]['hv_mean']:.6f} ± {results[value]['hv_std']:.6f}, "
              f"Feasible={results[value]['feasible_ratio_mean']:.4f} ± {results[value]['feasible_ratio_std']:.4f}, "
              f"Runtime={results[value]['runtime_mean']:.2f}s ± {results[value]['runtime_std']:.2f}s")
    
    return results


def build_fair_reference_points(all_algo_fronts):
    """
    Construct a fair reference point (consistent with the comparison experiment)
    """
    per_region = {}
    region_ids = set()
    for _, fronts in all_algo_fronts.items():
        region_ids.update(fronts.keys())
    
    for rid in region_ids:
        objs = []
        for _, fronts in all_algo_fronts.items():
            for ind in fronts.get(rid, []):
                if ind.is_feasible and ind.objectives is not None and finite_array(ind.objectives):
                    objs.append(ind.objectives.copy())
        if len(objs) == 0:
            per_region[rid] = np.array([1.0, 1.0, 1.0], dtype=float)
        else:
            arr = np.array(objs, dtype=float)
            worst = np.max(arr, axis=0)
            per_region[rid] = worst * 1.2 + 0.1
    return per_region


def plot_sensitivity(results, param_name, metric='hv_mean'):
    """
    Plot parameter sensitivity curves
    
    Parameters:
    - results: sensitivity analysis results
    - param_name: parameter name
    - metric: metric to plot
    """
    values = sorted(results.keys())
    means = [results[v][metric] for v in values]
    stds = [results[v][metric.replace('mean', 'std')] for v in values]
    
    plt.figure(figsize=(10, 6))
    plt.errorbar(values, means, yerr=stds, fmt='-o', capsize=5)
    plt.xlabel(param_name)
    plt.ylabel(metric)
    plt.title(f"Sensitivity of {metric} to {param_name}")
    plt.grid(True)
    
    output_dir = os.path.join(PROJECT_DIR, "figures", "sensitivity")
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)

    filename = f"{output_dir}/sensitivity_{param_name}_{metric}.png"
    plt.savefig(filename)
    plt.close()
    print(f"Saved plot to {filename}")


def save_results(results, param_name, scenario_name):
    """
    Save sensitivity analysis results to file
    
    Parameters:
    - results: sensitivity analysis results
    - param_name: parameter name
    - scenario_name: scenario name
    """
    output_dir = os.path.join(PROJECT_DIR, "results", "sensitivity")
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)

    filename = f"{output_dir}/sensitivity_{param_name}_{scenario_name}.txt"
    with open(filename, 'w', encoding='utf-8') as f:
        f.write(f"Parameter: {param_name}\n")
        f.write(f"Scenario: {scenario_name}\n")
        f.write("="*80 + "\n")
        f.write(f"{'Value':<15} {'HV Mean':<15} {'HV Std':<15} {'Feasible Mean':<15} {'Feasible Std':<15} {'Runtime Mean':<15} {'Runtime Std':<15}\n")
        f.write("-"*80 + "\n")
        
        for value in sorted(results.keys()):
            data = results[value]
            f.write(f"{value:<15} {data['hv_mean']:<15.6f} {data['hv_std']:<15.6f} ")
            f.write(f"{data['feasible_ratio_mean']:<15.4f} {data['feasible_ratio_std']:<15.4f} ")
            f.write(f"{data['runtime_mean']:<15.2f} {data['runtime_std']:<15.2f}\n")
    
    print(f"Saved results to {filename}")


def run_analysis(mode="full"):
    """
    Run parameter sensitivity analysis (settings consistent with the comparison experiment: repeats=10)
    
    Parameters:
    - mode: analysis mode, either "full" (complete) or "fast" (quick)
    """
    if mode == "full":
        scenarios = ["deadline_tight"]
        params_to_test = {
            'pop_size': [40, 60, 80, 100, 120],
            'repair_prob': [0.1, 0.2, 0.35, 0.5, 0.7],
            'base_federated_interval': [3, 4, 6, 8, 12],
            'similarity_threshold':[0.7, 0.8, 0.85, 0.9, 0.95],
            'near_feasible_threshold_ratio': [0.1, 0.15, 0.2, 0.3, 0.4],
        }
        repeats = 10
        max_generations = 50
        print("\n" + "="*100)
        print("Running FULL sensitivity analysis")
        print("This will take longer but provide more comprehensive results")
        print("Repeats: 10 (same as comparison experiment)")
        print("="*100)
    else:
        scenarios = ["medium"]
        params_to_test = {
            'pop_size': [60, 80, 100],
            'repair_prob': [0.2, 0.35, 0.5],
            'base_federated_interval': [4, 6, 8],
            'similarity_threshold': [0.7, 0.8, 0.85],
            'near_feasible_threshold_ratio': [0.15, 0.2, 0.3]
        }
        repeats = 3
        max_generations = 30
        print("\n" + "="*100)
        print("Running FAST sensitivity analysis")
        print("This will run faster with reduced parameter space")
        print("="*100)
    
    for scenario in scenarios:
        print(f"\n{'='*100}")
        print(f"Scenario: {scenario}")
        print(f"{'='*100}")
        
        for param_name, param_values in params_to_test.items():
            results = run_sensitivity_analysis(param_name, param_values, scenario, repeats, max_generations)
            save_results(results, param_name, scenario)
            plot_sensitivity(results, param_name, 'hv_mean')
            plot_sensitivity(results, param_name, 'feasible_ratio_mean')
            plot_sensitivity(results, param_name, 'runtime_mean')
    
    print(f"\n{'='*100}")
    print(f"Sensitivity analysis ({mode} mode) completed!")
    print(f"Results saved in 'results/sensitivity' (data) and 'figures/sensitivity' (figures)")
    print(f"{'='*100}")


def main():
    """
    Main function: execute the parameter sensitivity analysis
    """
    print("PFDM-CMOEA Parameter Sensitivity Analysis")
    print("="*60)
    print("Automatically selecting fast mode for analysis")
    print("="*60)
    # run_analysis("fast")
    run_analysis("full")


if __name__ == "__main__":
    main()