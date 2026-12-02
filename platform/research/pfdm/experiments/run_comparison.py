# -*- coding: utf-8 -*-
"""
Comparison experiment runner script
Used to compare the performance of PFDM-CMOEA against other algorithms
"""

import time
import numpy as np
import matplotlib.pyplot as plt
import os
import json
from typing import List, Dict, Any

from my_pfdm_cmoea3 import PFDM_CMOEA_PlusPlus, ScenarioFactory, set_seed, build_prior_reference_points, build_prior_normalization_bounds, format_summary, finite_array
from comparison_algorithms import create_algorithm

# Path setup (absolute, so the script works regardless of the current working directory)
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)


def run_comparison_experiment(
    scenario_name: str,
    algorithms: List[str],
    pop_size: int = 80,
    max_generations: int = 80,
    repeats: int = 5,
    verbose: bool = True
):
    """
    Run the comparison experiment
    
    Parameters:
    - scenario_name: scenario name
    - algorithms: list of algorithm names
    - pop_size: population size
    - max_generations: maximum number of generations
    - repeats: number of repeats
    - verbose: whether to print detailed information
    """
    print(f"\n{'='*100}")
    print(f"Running comparison experiment: {scenario_name}")
    print(f"Algorithms: {', '.join(algorithms)}")
    print(f"Pop size: {pop_size}, Max generations: {max_generations}, Repeats: {repeats}")
    print(f"{'='*100}")
    
    # Obtain scenario configuration
    if hasattr(ScenarioFactory, scenario_name):
        configs = getattr(ScenarioFactory, scenario_name)()
    else:
        raise ValueError(f"Scenario {scenario_name} not found")
    
    all_results = {}
    all_fronts = {}
    
    for algo_name in algorithms:
        print(f"\n{'='*80}")
        print(f"Running {algo_name}")
        print(f"{'='*80}")
        
        algo_results = []
        algo_fronts = []
        
        for i in range(repeats):
            if verbose:
                print(f"\nRepeat {i+1}/{repeats}")
            
            set_seed(42 + i)
            
            try:
                # Create algorithm instance
                if algo_name == "PFDM-CMOEA":
                    algo = PFDM_CMOEA_PlusPlus(
                        region_configs=configs,
                        pop_size=pop_size,
                        max_generations=max_generations,
                        total_membrane_capacity=80,
                        repair_prob=0.35,
                        base_federated_interval=6,
                        elite_injection_ratio=0.08,
                        similarity_threshold=0.50,
                        verbose=verbose,
                        print_interval=10
                    )
                else:
                    algo = create_algorithm(
                        algo_name,
                        configs,
                        pop_size=pop_size,
                        max_generations=max_generations,
                        verbose=verbose
                    )
                
                # Run the algorithm
                start_time = time.time()
                fronts = algo.run()
                runtime = time.time() - start_time
                
                # Collect results
                algo_fronts.append(fronts)
                
                if verbose:
                    print(f"Runtime: {runtime:.2f}s")
                    
            except Exception as e:
                print(f"Error running {algo_name}: {e}")
                continue
        
        all_fronts[algo_name] = algo_fronts
    
    # P0-2: use a reference point based on problem prior bounds (algorithm-agnostic); all algorithms share the same reference point
    # P0-4: terminology calibration - "federation/transfer" uniformly uses SG-ET semantics
    print(f"\n{'='*100}")
    print("Building prior-based reference points (algorithm-independent)")
    print(f"{'='*100}")
    
    ref_points = build_prior_reference_points(configs)
    norm_bounds = build_prior_normalization_bounds(configs)
    
    # Global normalization bounds: use the problem-prior ideal/nadir
    global_min_dict = {rid: norm_bounds[rid][0] for rid in norm_bounds}
    global_max_dict = {rid: norm_bounds[rid][1] for rid in norm_bounds}
    
    # For cross-region aggregated normalization, use a unified bound across all regions
    all_ideals = np.array([norm_bounds[rid][0] for rid in norm_bounds])
    all_nadirs = np.array([norm_bounds[rid][1] for rid in norm_bounds])
    global_min = np.min(all_ideals, axis=0)
    global_max = np.max(all_nadirs, axis=0)
    
    print(f"Prior-based global min: {global_min}")
    print(f"Prior-based global max: {global_max}")
    
    # Compute performance metrics for each algorithm
    print(f"\n{'='*100}")
    print("Calculating performance metrics")
    print(f"{'='*100}")
    
    performance_summary = {}
    for algo_name in algorithms:
        if algo_name not in all_fronts:
            continue
        
        algo_fronts = all_fronts[algo_name]
        if not algo_fronts:
            continue
        
        algo_summaries = []
        for fronts in algo_fronts:
            if algo_name == "PFDM-CMOEA":
                # Re-create the algorithm instance to compute the summary
                algo = PFDM_CMOEA_PlusPlus(
                    region_configs=configs,
                    pop_size=pop_size,
                    max_generations=max_generations
                )
                # Manually set results
                algo.feasible_membrane = fronts
                algo.populations = fronts
                summary = algo.summarize(ref_points=ref_points, use_population_front=False, 
                                        global_min=global_min, global_max=global_max)
            else:
                # Use the comparison algorithm's summary method
                algo = create_algorithm(
                    algo_name,
                    configs,
                    pop_size=pop_size,
                    max_generations=max_generations
                )
                algo.results = fronts
                summary = algo.summarize(ref_points=ref_points, 
                                        global_min=global_min, global_max=global_max)
            
            algo_summaries.append(summary)
        
        performance_summary[algo_name] = algo_summaries
    
    # Print results
    print(f"\n{'='*120}")
    print("Comparison Results Summary")
    print(f"{'='*120}")
    
    for algo_name, summaries in performance_summary.items():
        print(f"\n{'='*100}")
        print(f"Algorithm: {algo_name}")
        print(f"{'='*100}")
        
        if not summaries:
            print("No results available")
            continue
        
        # Compute average performance
        avg_hv = []
        avg_feasible_ratio = []
        avg_delay = []
        avg_energy = []
        avg_risk = []
        
        for summary in summaries:
            for rid, item in summary.items():
                avg_hv.append(item['hv'])
                avg_feasible_ratio.append(item['feasible_count'] / max(1, item['pop_size']))
                if 'delay_mean' in item and not np.isnan(item['delay_mean']):
                    avg_delay.append(item['delay_mean'])
                if 'energy_mean' in item and not np.isnan(item['energy_mean']):
                    avg_energy.append(item['energy_mean'])
                if 'risk_mean' in item and not np.isnan(item['risk_mean']):
                    avg_risk.append(item['risk_mean'])
        
        print(f"Average HV: {np.mean(avg_hv):.6f} ± {np.std(avg_hv):.6f}")
        print(f"Average Feasible Ratio: {np.mean(avg_feasible_ratio):.4f} ± {np.std(avg_feasible_ratio):.4f}")
        if avg_delay:
            print(f"Average Delay: {np.mean(avg_delay):.4f} ± {np.std(avg_delay):.4f}")
        if avg_energy:
            print(f"Average Energy: {np.mean(avg_energy):.6f} ± {np.std(avg_energy):.6f}")
        if avg_risk:
            print(f"Average Risk: {np.mean(avg_risk):.4f} ± {np.std(avg_risk):.4f}")
    
    print(f"\n{'='*120}")
    print("Comparison experiment completed!")
    print(f"{'='*120}")
    
    # Save results to file
    save_results(scenario_name, performance_summary)
    
    # Plot performance comparison charts
    plot_performance_comparison(scenario_name, performance_summary)


def save_results(scenario_name: str, performance_summary: Dict[str, List[Dict[int, Dict[str, Any]]]]):
    """
    Save experiment results to file
    
    Parameters:
    - scenario_name: scenario name
    - performance_summary: performance summary
    """
    # Create result save directory
    output_dir = os.path.join(PROJECT_DIR, "results", "comparison")
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)

    # Save detailed results to JSON file
    json_path = os.path.join(output_dir, f"{scenario_name}_results.json")
    
    # Convert results to a serializable format
    serializable_summary = {}
    for algo_name, summaries in performance_summary.items():
        serializable_summaries = []
        for summary in summaries:
            serializable_summary_item = {}
            for rid, item in summary.items():
                serializable_item = {}
                for key, value in item.items():
                    if isinstance(value, np.ndarray):
                        serializable_item[key] = value.tolist()
                    elif isinstance(value, float) and np.isnan(value):
                        serializable_item[key] = None
                    else:
                        serializable_item[key] = value
                serializable_summary_item[rid] = serializable_item
            serializable_summaries.append(serializable_summary_item)
        serializable_summary[algo_name] = serializable_summaries
    
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(serializable_summary, f, indent=2, ensure_ascii=False)
    print(f"Results saved to {json_path}")
    
    # Save summary results to text file
    txt_path = os.path.join(output_dir, f"{scenario_name}_summary.txt")
    with open(txt_path, 'w', encoding='utf-8') as f:
        f.write(f"Scenario: {scenario_name}\n")
        f.write("=" * 120 + "\n")
        f.write(f"{'Algorithm':<20} {'HV Mean':<15} {'HV Std':<15} {'Feasible Ratio':<15} {'Delay Mean':<15} {'Energy Mean':<15} {'Risk Mean':<15}\n")
        f.write("-" * 120 + "\n")
        
        for algo_name, summaries in performance_summary.items():
            if not summaries:
                f.write(f"{algo_name:<20} {'N/A':<15} {'N/A':<15} {'N/A':<15} {'N/A':<15} {'N/A':<15} {'N/A':<15}\n")
                continue
            
            avg_hv = []
            avg_feasible_ratio = []
            avg_delay = []
            avg_energy = []
            avg_risk = []
            
            for summary in summaries:
                for rid, item in summary.items():
                    avg_hv.append(item['hv'])
                    avg_feasible_ratio.append(item['feasible_count'] / max(1, item['pop_size']))
                    if 'delay_mean' in item and not np.isnan(item['delay_mean']):
                        avg_delay.append(item['delay_mean'])
                    if 'energy_mean' in item and not np.isnan(item['energy_mean']):
                        avg_energy.append(item['energy_mean'])
                    if 'risk_mean' in item and not np.isnan(item['risk_mean']):
                        avg_risk.append(item['risk_mean'])
            
            hv_mean = np.mean(avg_hv)
            hv_std = np.std(avg_hv)
            feasible_mean = np.mean(avg_feasible_ratio)
            delay_mean = np.mean(avg_delay) if avg_delay else np.nan
            energy_mean = np.mean(avg_energy) if avg_energy else np.nan
            risk_mean = np.mean(avg_risk) if avg_risk else np.nan
            
            f.write(f"{algo_name:<20} {hv_mean:<15.6f} {hv_std:<15.6f} {feasible_mean:<15.4f} ")
            f.write(f"{delay_mean:<15.4f} {energy_mean:<15.6f} {risk_mean:<15.4f}\n")
    
    print(f"Summary saved to {txt_path}")


def plot_performance_comparison(scenario_name: str, performance_summary: Dict[str, List[Dict[int, Dict[str, Any]]]]):
    """
    Plot performance comparison charts
    
    Parameters:
    - scenario_name: scenario name
    - performance_summary: performance summary
    """
    # Create result save directory
    output_dir = os.path.join(PROJECT_DIR, "figures", "comparison")
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)

    # Extract data
    algorithms = []
    hv_means = []
    hv_stds = []
    feasible_ratios = []
    feasible_stds = []
    delays = []
    delay_stds = []
    energies = []
    energy_stds = []
    risks = []
    risk_stds = []
    
    for algo_name, summaries in performance_summary.items():
        if not summaries:
            continue
        
        algorithms.append(algo_name)
        
        avg_hv = []
        avg_feasible_ratio = []
        avg_delay = []
        avg_energy = []
        avg_risk = []
        
        for summary in summaries:
            for rid, item in summary.items():
                avg_hv.append(item['hv'])
                avg_feasible_ratio.append(item['feasible_count'] / max(1, item['pop_size']))
                if 'delay_mean' in item and not np.isnan(item['delay_mean']):
                    avg_delay.append(item['delay_mean'])
                if 'energy_mean' in item and not np.isnan(item['energy_mean']):
                    avg_energy.append(item['energy_mean'])
                if 'risk_mean' in item and not np.isnan(item['risk_mean']):
                    avg_risk.append(item['risk_mean'])
        
        hv_means.append(np.mean(avg_hv))
        hv_stds.append(np.std(avg_hv))
        feasible_ratios.append(np.mean(avg_feasible_ratio))
        feasible_stds.append(np.std(avg_feasible_ratio))
        delays.append(np.mean(avg_delay) if avg_delay else np.nan)
        delay_stds.append(np.std(avg_delay) if avg_delay else np.nan)
        energies.append(np.mean(avg_energy) if avg_energy else np.nan)
        energy_stds.append(np.std(avg_energy) if avg_energy else np.nan)
        risks.append(np.mean(avg_risk) if avg_risk else np.nan)
        risk_stds.append(np.std(avg_risk) if avg_risk else np.nan)
    
    # Plot HV comparison chart
    plt.figure(figsize=(12, 6))
    plt.bar(algorithms, hv_means, yerr=hv_stds, capsize=5)
    plt.xlabel('Algorithm')
    plt.ylabel('Hypervolume (HV)')
    plt.title(f'Hypervolume Comparison - {scenario_name}')
    plt.xticks(rotation=45, ha='right')
    plt.tight_layout()
    hv_path = os.path.join(output_dir, f"{scenario_name}_hv_comparison.png")
    plt.savefig(hv_path, dpi=300, bbox_inches='tight')
    plt.close()
    print(f"HV comparison plot saved to {hv_path}")
    
    # Plot feasibility-rate comparison chart
    plt.figure(figsize=(12, 6))
    plt.bar(algorithms, feasible_ratios, yerr=feasible_stds, capsize=5)
    plt.xlabel('Algorithm')
    plt.ylabel('Feasible Ratio')
    plt.title(f'Feasible Ratio Comparison - {scenario_name}')
    plt.xticks(rotation=45, ha='right')
    plt.tight_layout()
    feasible_path = os.path.join(output_dir, f"{scenario_name}_feasible_comparison.png")
    plt.savefig(feasible_path, dpi=300, bbox_inches='tight')
    plt.close()
    print(f"Feasible ratio comparison plot saved to {feasible_path}")
    
    # Plot objective-value comparison chart (if data available)
    if any(not np.isnan(d) for d in delays):
        plt.figure(figsize=(12, 6))
        plt.bar(algorithms, delays, yerr=delay_stds, capsize=5)
        plt.xlabel('Algorithm')
        plt.ylabel('Average Delay')
        plt.title(f'Delay Comparison - {scenario_name}')
        plt.xticks(rotation=45, ha='right')
        plt.tight_layout()
        delay_path = os.path.join(output_dir, f"{scenario_name}_delay_comparison.png")
        plt.savefig(delay_path, dpi=300, bbox_inches='tight')
        plt.close()
        print(f"Delay comparison plot saved to {delay_path}")
    
    if any(not np.isnan(e) for e in energies):
        plt.figure(figsize=(12, 6))
        plt.bar(algorithms, energies, yerr=energy_stds, capsize=5)
        plt.xlabel('Algorithm')
        plt.ylabel('Average Energy')
        plt.title(f'Energy Comparison - {scenario_name}')
        plt.xticks(rotation=45, ha='right')
        plt.tight_layout()
        energy_path = os.path.join(output_dir, f"{scenario_name}_energy_comparison.png")
        plt.savefig(energy_path, dpi=300, bbox_inches='tight')
        plt.close()
        print(f"Energy comparison plot saved to {energy_path}")
    
    if any(not np.isnan(r) for r in risks):
        plt.figure(figsize=(12, 6))
        plt.bar(algorithms, risks, yerr=risk_stds, capsize=5)
        plt.xlabel('Algorithm')
        plt.ylabel('Average Risk')
        plt.title(f'Risk Comparison - {scenario_name}')
        plt.xticks(rotation=45, ha='right')
        plt.tight_layout()
        risk_path = os.path.join(output_dir, f"{scenario_name}_risk_comparison.png")
        plt.savefig(risk_path, dpi=300, bbox_inches='tight')
        plt.close()
        print(f"Risk comparison plot saved to {risk_path}")


def main():
    """
    Main function
    """
    # Define the algorithms to compare
    algorithms = [
        "PFDM-CMOEA",
        "MOPSO-CD",
        "DRLOS-EMCMO",
        "IMTCMO",
        "IMTCMO-BS",
        "MTDMS"
    ]
    
    # Define the scenarios to test
    scenarios = [
        "medium",
        "high_heterogeneity",
        "deadline_tight",
        "security_sensitive"
    ]
    
    # Run the comparison experiment
    for scenario in scenarios:
        run_comparison_experiment(
            scenario_name=scenario,
            algorithms=algorithms,
            pop_size=80,
            max_generations=50,
            repeats=10,
            verbose=True
        )


if __name__ == "__main__":
    main()
