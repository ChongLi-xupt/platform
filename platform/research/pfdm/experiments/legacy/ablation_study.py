# -*- coding: utf-8 -*-
"""
Ablation-study framework
Analyzes the contribution of each core PFDM-CMOEA mechanism
"""

import time
import numpy as np
import matplotlib.pyplot as plt
import sys
import os
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass
from enum import Enum

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'core'))

from my_pfdm_cmoea3 import (
    PFDM_CMOEA_PlusPlus, ScenarioFactory, set_seed,
    Solution, ReferenceVectorManager, PersonalizedFederationHub,
    DynamicDualMembraneController, SmartPushPullController,
    ProblemAwareVariation, FastRepairOperator,
    unique_solutions, finite_array,
    build_fair_reference_points
)


class AblationVariant(Enum):
    FULL = "A0_Full"
    NO_FEDERATION = "A1_NoFed"
    NO_DUAL_MEMBRANE = "A2_NoDualMem"
    NO_REPAIR = "A3_NoRepair"
    NO_REF_VECTOR = "A4_NoRefVec"
    NO_NEAR_FEASIBLE = "A5_NoNearFeasible"


ABLATION_CONFIGS = {
    AblationVariant.FULL: {
        "name": "Full algorithm",
        "description": "PFDM-CMOEA with all core mechanisms enabled",
        "params": {}
    },
    AblationVariant.NO_FEDERATION: {
        "name": "No elite transfer (NoTransfer)",  # P0-4: terminology calibration
        "description": "Removes the similarity-gated elite transfer (SG-ET) mechanism",
        "params": {"base_federated_interval": 9999}
    },
    AblationVariant.NO_DUAL_MEMBRANE: {
        "name": "No dual membrane (NoDualMem)",
        "description": "Removes the FM/EM dual membrane, keeping a single population",
        "params": {}
    },
    AblationVariant.NO_REPAIR: {
        "name": "No fast repair (NoRepair)",
        "description": "Disables constraint repair (repair_prob=0)",
        "params": {"repair_prob": 0.0}
    },
    AblationVariant.NO_REF_VECTOR: {
        "name": "No reference vectors (NoRefVec)",
        "description": "Replaces reference-vector-guided environmental selection with random selection",
        "params": {}
    },
    AblationVariant.NO_NEAR_FEASIBLE: {
        "name": "No near-feasible bias (NoNearFeasible)",
        "description": "Removes near-feasible retention (near_feasible_threshold_ratio=0)",
        "params": {"near_feasible_threshold_ratio": 0.0}
    },
}


class AblationStudy:
    def __init__(
        self,
        scenario_name: str = "high_heterogeneity",
        pop_size: int = 80,
        max_generations: int = 80,
        repeats: int = 5,
        verbose: bool = True,
        output_dir: str = "ablation_results",
        configs: Optional[List[Any]] = None,
    ):
        self.scenario_name = scenario_name
        self.pop_size = pop_size
        self.max_generations = max_generations
        self.repeats = repeats
        self.verbose = verbose
        self.output_dir = output_dir

        os.makedirs(output_dir, exist_ok=True)

        # Seed fix: reuse externally supplied configs instead of calling ScenarioFactory
        # again (its internal fixed set_seed would override the caller's trial seed)
        if configs is not None:
            self.configs = configs
        else:
            self.configs = getattr(ScenarioFactory, scenario_name)()
        self.results: Dict[AblationVariant, Dict[str, Any]] = {}

    def _create_variant(
        self,
        variant: AblationVariant,
        extra_params: Optional[Dict[str, Any]] = None
    ) -> PFDM_CMOEA_PlusPlus:
        params = ABLATION_CONFIGS[variant]["params"].copy()
        if extra_params:
            params.update(extra_params)

        algo = PFDM_CMOEA_PlusPlus(
            region_configs=self.configs,
            pop_size=self.pop_size,
            max_generations=self.max_generations,
            total_membrane_capacity=80,
            repair_prob=params.get("repair_prob", 0.35),
            base_federated_interval=params.get("base_federated_interval", 6),
            elite_injection_ratio=0.08,
            near_feasible_threshold_ratio=params.get("near_feasible_threshold_ratio", 0.20),
            similarity_threshold=0.50,
            ref_divisions=6,
            verbose=False
        )

        if variant == AblationVariant.NO_DUAL_MEMBRANE:
            def single_membrane_update(self, rid, candidates, generation):
                candidates = unique_solutions([
                    ind for ind in candidates
                    if ind is not None and ind.objectives is not None and finite_array(ind.objectives)
                ])
                self.populations[rid] = candidates[:self.pop_size]
                self.feasible_membrane[rid] = []
                self.exploration_membrane[rid] = []

            algo.update_membranes = single_membrane_update.__get__(algo, type(algo))
            algo.feasible_membrane = {rid: [] for rid in algo.region_ids}
            algo.exploration_membrane = {rid: [] for rid in algo.region_ids}

        if variant == AblationVariant.NO_REF_VECTOR:
            for rid in algo.region_ids:
                algo.ref_managers[rid] = RandomReferenceManager(n_obj=3)

        if variant == AblationVariant.NO_FEDERATION:
            def no_fed_current_interval(self, generation):
                return 9999
            algo.current_federated_interval = no_fed_current_interval.__get__(algo, type(algo))

        return algo

    def _run_single_trial(
        self,
        variant: AblationVariant,
        trial_idx: int
    ) -> Tuple[Dict[str, Any], PFDM_CMOEA_PlusPlus]:
        """Run one ablation trial; returns (result dict, algo instance).

        The algo instance keeps the final population state for unified-reference HV recomputation.
        """
        set_seed(42 + trial_idx)

        algo = self._create_variant(variant)
        start_time = time.time()
        fronts = algo.run()
        runtime = time.time() - start_time

        if variant in [AblationVariant.NO_DUAL_MEMBRANE, AblationVariant.NO_REPAIR]:
            # NoDualMem / NoRepair variants: the feasible membrane is nearly empty; use the population front
            summary = algo.summarize(use_population_front=True)
            region_hvs = []
            region_feasible_ratios = []
            for rid, s in summary.items():
                hv = s.get('hv', 0.0)
                pop_size = s.get('pop_size', 80)
                feasible_count = s.get('feasible_count', 0)
                feasible_ratio = feasible_count / max(1, pop_size)
                region_hvs.append(hv)
                region_feasible_ratios.append(feasible_ratio)
        else:
            # Other variants: consistent with the comparison experiment
            # Save the feasible membrane, then mimic the comparison experiment in summarize
            saved_feasible_membrane = {rid: [x.copy() for x in algo.feasible_membrane[rid]] for rid in algo.region_ids}
            saved_populations = {rid: [x.copy() for x in algo.populations[rid]] for rid in algo.region_ids}
            
            # Assign the feasible membrane to populations so feasible_count equals pop_size
            for rid in algo.region_ids:
                algo.populations[rid] = [x.copy() for x in algo.feasible_membrane[rid]]
            
            # Compute the summary
            summary = algo.summarize(use_population_front=False)
            
            # Restore the original data
            for rid in algo.region_ids:
                algo.populations[rid] = saved_populations[rid]
                algo.feasible_membrane[rid] = saved_feasible_membrane[rid]
            
            # Feasibility ratio: consistent with the comparison experiment (feasible_count / pop_size)
            region_hvs = []
            region_feasible_ratios = []
            for rid, s in summary.items():
                hv = s.get('hv', 0.0)
                pop_size = s.get('pop_size', 80)
                feasible_count = s.get('feasible_count', 0)
                feasible_ratio = feasible_count / max(1, pop_size)
                region_hvs.append(hv)
                region_feasible_ratios.append(feasible_ratio)

        result = {
            "hv_mean": float(np.mean(region_hvs)),
            "hv_std": float(np.std(region_hvs)),
            "hv_per_region": region_hvs,
            "feasible_ratio_mean": float(np.mean(region_feasible_ratios)),
            "feasible_ratio_std": float(np.std(region_feasible_ratios)),
            "feasible_ratio_per_region": region_feasible_ratios,
            "runtime": runtime,
            "fronts": fronts
        }
        return result, algo

    def run_variant(
        self,
        variant: AblationVariant,
        show_progress: bool = True
    ) -> Tuple[Dict[str, Any], List[PFDM_CMOEA_PlusPlus]]:
        """Run all repeats of a variant.

        Returns:
            (aggregated_results, algo_instances): aggregated results and per-trial instances
        """
        if show_progress:
            print(f"\n{'='*80}")
            print(f"Running ablation variant: {variant.value} - {ABLATION_CONFIGS[variant]['name']}")
            print(f"{'='*80}")
            print(f"Description: {ABLATION_CONFIGS[variant]['description']}")

        trial_results = []
        algo_instances = []
        for i in range(self.repeats):
            if show_progress:
                print(f"  Trial {i+1}/{self.repeats}...", end=" ")

            result, algo = self._run_single_trial(variant, i)
            trial_results.append(result)
            algo_instances.append(algo)

            if show_progress:
                print(f"HV={result['hv_mean']:.6f}, Feasible={result['feasible_ratio_mean']:.2%}, Runtime={result['runtime']:.1f}s")

        aggregated = {
            "hv_mean": float(np.mean([r['hv_mean'] for r in trial_results])),
            "hv_std": float(np.std([r['hv_mean'] for r in trial_results])),
            "hv_min": float(np.min([r['hv_mean'] for r in trial_results])),
            "hv_max": float(np.max([r['hv_mean'] for r in trial_results])),
            "feasible_ratio_mean": float(np.mean([r['feasible_ratio_mean'] for r in trial_results])),
            "feasible_ratio_std": float(np.std([r['feasible_ratio_mean'] for r in trial_results])),
            "runtime_mean": float(np.mean([r['runtime'] for r in trial_results])),
            "runtime_std": float(np.std([r['runtime'] for r in trial_results])),
            "trial_results": trial_results
        }

        return aggregated, algo_instances

    def run_all_variants(self) -> Dict[AblationVariant, Dict[str, Any]]:
        """Run all ablation variants and recompute HV under unified reference points

        Workflow:
        1. Run each variant `repeats` times, keeping algo instances (population/membrane state)
        2. After all variants finish, build unified reference points from all feasible solutions
        3. Recompute each variant's HV with the unified points (algo.summarize(ref_points=...))
        4. Output results and plot
        """
        print(f"\n{'#'*100}")
        print(f"# Ablation study started")
        print(f"# Scenario: {self.scenario_name}")
        print(f"# Pop size: {self.pop_size}, max generations: {self.max_generations}, repeats: {self.repeats}")
        print(f"# Variants: {len(AblationVariant)}")
        print(f"{'#'*100}")

        # ---------------------------------------------------------------
        # Step 1: run all variants, keeping algo instances and results
        # ---------------------------------------------------------------
        variant_algos: Dict[AblationVariant, List[PFDM_CMOEA_PlusPlus]] = {}

        for variant in AblationVariant:
            aggregated, algo_instances = self.run_variant(variant)
            self.results[variant] = aggregated
            variant_algos[variant] = algo_instances

        # ---------------------------------------------------------------
        # Step 2: collect all feasible solutions and compute global min/max (as in the comparison)
        # ---------------------------------------------------------------
        print(f"\n{'='*100}")
        print("Building unified reference points (same as comparison experiment)")
        print(f"{'='*100}")

        all_objectives = []
        for variant, algo_instances in variant_algos.items():
            for algo in algo_instances:
                for rid in algo.region_ids:
                    for sol in algo.feasible_membrane.get(rid, []):
                        if sol.is_feasible and sol.objectives is not None and finite_array(sol.objectives):
                            all_objectives.append(sol.objectives)
        
        if all_objectives:
            all_objs_array = np.array(all_objectives)
            global_min = np.min(all_objs_array, axis=0)
            global_max = np.max(all_objs_array, axis=0)
        else:
            global_min = np.array([0.0, 0.0, 0.0])
            global_max = np.array([1.0, 1.0, 1.0])
        
        print(f"Global min: {global_min}")
        print(f"Global max: {global_max}")

        all_fronts_for_ref = self._collect_fronts_from_algos(variant_algos)
        ref_points = build_fair_reference_points(all_fronts_for_ref)

        print(f"\nReference points per region:")
        for rid, ref in ref_points.items():
            print(f"  Region {rid}: {ref}")

        # ---------------------------------------------------------------
        # Step 3: recompute each variant's HV under the unified reference points
        # ---------------------------------------------------------------
        print(f"\n{'='*100}")
        print("Recalculating HV with unified reference points")
        print(f"{'='*100}")

        for variant in AblationVariant:
            self._refresh_hv_with_ref(variant, variant_algos[variant], ref_points, global_min, global_max)

        self._normalize_hv()

        # ---------------------------------------------------------------
        # Step 4: output results and plot
        # ---------------------------------------------------------------
        self._print_summary_table()
        self._save_results()
        self._plot_comparison()

        return self.results

    def _collect_fronts_from_algos(
        self,
        variant_algos: Dict[AblationVariant, List[PFDM_CMOEA_PlusPlus]]
    ) -> Dict[str, Dict[int, List]]:
        """Collect feasible fronts of all variants and repeats to build unified reference points"""
        all_fronts = {}
        for variant, algos in variant_algos.items():
            for i, algo in enumerate(algos):
                fronts = {}
                for rid in algo.region_ids:
                    front = algo.extract_population_nd_front(rid)
                    feasible_front = [
                        x for x in front
                        if x.is_feasible and x.objectives is not None and finite_array(x.objectives)
                    ]
                    fronts[rid] = feasible_front
                key = f"{variant.value}_{i}"
                all_fronts[key] = fronts
        return all_fronts

    def _refresh_hv_with_ref(
        self,
        variant: AblationVariant,
        algos: List[PFDM_CMOEA_PlusPlus],
        ref_points: Dict[int, np.ndarray],
        global_min=None,
        global_max=None,
    ):
        """Recompute per-repeat HV under unified reference points and update self.results
        Consistent with the comparison experiment: global min/max normalization.
        """
        # Weak-constraint variants use the population front; others use the feasible membrane
        use_pop_front = variant in [AblationVariant.NO_DUAL_MEMBRANE, AblationVariant.NO_REPAIR]
        
        trial_hvs = []
        for algo in algos:
            summary = algo.summarize(
                ref_points=ref_points,
                use_population_front=use_pop_front,
                global_min=global_min,
                global_max=global_max
            )
            region_hvs = [s['hv'] for s in summary.values()]
            trial_hvs.append(float(np.mean(region_hvs)))

        r = self.results[variant]
        r['hv_raw'] = float(np.mean(trial_hvs))
        r['hv_std'] = float(np.std(trial_hvs))
        r['hv_min'] = float(np.min(trial_hvs))
        r['hv_max'] = float(np.max(trial_hvs))

        print(f"  {ABLATION_CONFIGS[variant]['name']:<30} "
              f"HV(raw)={r['hv_raw']:>10.4f} ± {r['hv_std']:>8.4f}")

    def _normalize_hv(self):
        all_hv_raw = [self.results[v]['hv_raw'] for v in AblationVariant if v in self.results]
        hv_min = min(all_hv_raw)
        hv_max = max(all_hv_raw)
        hv_range = hv_max - hv_min

        for variant in AblationVariant:
            if variant not in self.results:
                continue
            r = self.results[variant]
            if hv_range > 1e-12:
                r['hv_norm'] = (r['hv_raw'] - hv_min) / hv_range
            else:
                r['hv_norm'] = 0.5

    def _print_summary_table(self, variants: Optional[List[AblationVariant]] = None):
        if variants is None:
            variants = list(AblationVariant)

        print(f"\n{'='*120}")
        print("Ablation results summary")
        print(f"{'='*120}")
        print(f"{'Variant':<25} {'HV Norm':>10} {'HV Raw':>12} {'Feasible%':>12} {'Runtime(s)':>12}")
        print(f"{'-'*120}")

        for variant in variants:
            if variant not in self.results:
                continue
            r = self.results[variant]
            print(f"{ABLATION_CONFIGS[variant]['name']:<25} "
                  f"{r['hv_norm']:>10.4f} "
                  f"{r['hv_raw']:>12.4f} "
                  f"{r['feasible_ratio_mean']*100:>11.2f}% "
                  f"{r['runtime_mean']:>11.2f}s")

        print(f"{'-'*120}")

    def _save_results(self):
        import json
        output_file = os.path.join(self.output_dir, f"ablation_results_{self.scenario_name}.json")

        serializable_results = {}
        for variant, data in self.results.items():
            serializable_results[variant.value] = {
                k: v for k, v in data.items()
                if k != "trial_results"
            }

        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(serializable_results, f, indent=2, ensure_ascii=False)

        print(f"\nResults saved to: {output_file}")

    def _save_intermediate_results(self):
        self._save_results()

    def _plot_comparison(self):
        variants = list(AblationVariant)
        hvs = [self.results[v]["hv_norm"] for v in variants]
        hv_stds = [self.results[v]["hv_std"] for v in variants]
        feasible_ratios = [self.results[v]["feasible_ratio_mean"] * 100 for v in variants]

        fig, axes = plt.subplots(1, 2, figsize=(16, 6))

        names = [ABLATION_CONFIGS[v]['name'].split(' (')[0] for v in variants]
        colors = plt.cm.tab10(np.linspace(0, 1, len(variants)))

        ax1 = axes[0]
        bars1 = ax1.bar(range(len(variants)), hvs, yerr=hv_stds, capsize=3, color=colors, alpha=0.8)
        ax1.set_xticks(range(len(variants)))
        ax1.set_xticklabels(names, rotation=45, ha='right', fontsize=8)
        ax1.set_ylabel('Normalized Hypervolume (HV)', fontsize=11)
        ax1.set_title('HV Comparison Across Ablation Variants (Normalized 0-1)', fontsize=12)
        ax1.set_ylim(0, 1.1)
        ax1.grid(axis='y', alpha=0.3)

        for i, (bar, hv) in enumerate(zip(bars1, hvs)):
            ax1.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.02,
                    f'{hv:.3f}', ha='center', va='bottom', fontsize=7)

        ax2 = axes[1]
        bars2 = ax2.bar(range(len(variants)), feasible_ratios, color=colors, alpha=0.8)
        ax2.set_xticks(range(len(variants)))
        ax2.set_xticklabels(names, rotation=45, ha='right', fontsize=8)
        ax2.set_ylabel('Feasible Ratio (%)', fontsize=11)
        ax2.set_title('Feasible Ratio Comparison Across Ablation Variants', fontsize=12)
        ax2.set_ylim(0, 110)
        ax2.grid(axis='y', alpha=0.3)

        for bar, fr in zip(bars2, feasible_ratios):
            ax2.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 2,
                    f'{fr:.1f}%', ha='center', va='bottom', fontsize=7)

        plt.tight_layout()

        output_file = os.path.join(self.output_dir, f"ablation_comparison_{self.scenario_name}.png")
        plt.savefig(output_file, dpi=150, bbox_inches='tight')
        print(f"Plot saved to: {output_file}")
        plt.close()


class FixedMembraneController:
    def __init__(self, total_capacity: int):
        self.total_capacity = total_capacity

    def get_sizes(self, generation: int, max_generations: int) -> Tuple[int, int]:
        fm_size = self.total_capacity // 2
        em_size = self.total_capacity - fm_size
        return fm_size, em_size


class FixedPushPullController:
    def get_mode(self, generation: int, max_generations: int) -> str:
        return "balance"


class FixedVariation:
    def __init__(self, config):
        self.cfg = config

    def sample_F_CR(self) -> Tuple[float, float]:
        return 0.5, 0.5

    def record_success(self, F: float, CR: float):
        pass

    def discrete_recombine(self, p1: Solution, p2: Solution) -> np.ndarray:
        cfg = self.cfg
        child_x = np.zeros_like(p1.offload_decisions)
        for i in range(cfg.n_tasks):
            if np.random.rand() < 0.5:
                child_x[i] = p1.offload_decisions[i]
            else:
                child_x[i] = p2.offload_decisions[i]

            if np.random.rand() < 0.10:
                child_x[i, :] = 0
                child_x[i, np.random.randint(cfg.n_servers)] = 1

            if np.sum(child_x[i]) != 1:
                child_x[i, :] = 0
                child_x[i, np.random.randint(cfg.n_servers)] = 1
        return child_x

    def continuous_de(self, target: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray, F: float, CR: float):
        mutant = a + F * (b - c)
        trial = target.copy().flatten()
        mutant_flat = mutant.flatten()
        dim = len(trial)
        mask = np.random.rand(dim) < CR
        j_rand = np.random.randint(dim)
        mask[j_rand] = True
        trial[mask] = mutant_flat[mask]
        return trial.reshape(target.shape)

    def generate_offspring(self, parents: List[Solution], mating_pool: List[Solution]) -> Tuple[List[Solution], List[Tuple[float, float]]]:
        n = len(parents)
        if n == 0:
            return [], []
        pool = unique_solutions(mating_pool)
        if len(pool) < 3:
            pool = parents[:] + parents[:]

        offspring = []
        params = []

        for i in range(n):
            p1 = parents[i]
            p2 = pool[np.random.randint(len(pool))]
            F, CR = self.sample_F_CR()
            params.append((F, CR))

            child_x = self.discrete_recombine(p1, p2)

            if len(pool) >= 3:
                idxs = np.random.choice(len(pool), 3, replace=False)
            else:
                idxs = [0, 0, 0]
            a, b, c = [pool[idx] for idx in idxs]

            child_cpu = self.continuous_de(p1.cpu_allocation, a.cpu_allocation, b.cpu_allocation, c.cpu_allocation, F, CR)
            child_bw = self.continuous_de(p1.bandwidth_allocation, a.bandwidth_allocation, b.bandwidth_allocation, c.bandwidth_allocation, F, CR)

            for t in range(self.cfg.n_tasks):
                for s in range(self.cfg.n_servers):
                    child_cpu[t, s] = np.clip(child_cpu[t, s], 0.0, self.cfg.cpu_capacities[s])
                    child_bw[t, s] = np.clip(child_bw[t, s], 0.0, self.cfg.bandwidth_capacities[s])
                    if child_x[t, s] < 0.5:
                        child_cpu[t, s] = 0.0
                        child_bw[t, s] = 0.0

            offspring.append(Solution(child_x, child_cpu, child_bw))

        return offspring, params


class RandomReferenceManager:
    def __init__(self, n_obj: int, divisions: int = 6):
        self.n_obj = n_obj
        self.divisions = divisions
        self.vectors = np.random.rand(100, n_obj)
        self.n_niches = 100

    def normalize_objs(self, objs):
        return objs, None, None

    def associate(self, norm_objs):
        n = len(norm_objs)
        return np.random.randint(0, self.n_niches, size=n), np.random.rand(n) * 0.1

    def apd(self, obj, ref_idx, angle, generation, max_gen):
        return np.random.rand()


def run_quick_ablation(scenario: str = "medium", repeats: int = 3):
    study = AblationStudy(
        scenario_name=scenario,
        pop_size=80,
        max_generations=50,
        repeats=repeats,
        verbose=True,
        output_dir="ablation_results"
    )

    variants = [
        AblationVariant.FULL,
        AblationVariant.NO_FEDERATION,
        AblationVariant.NO_DUAL_MEMBRANE,
        AblationVariant.NO_REPAIR,
        AblationVariant.NO_REF_VECTOR,
        AblationVariant.NO_NEAR_FEASIBLE,
    ]

    print(f"\n{'#'*100}")
    print(f"# Quick ablation (6 core variants)")
    print(f"# Scenario: {scenario}")
    print(f"{'#'*100}")

    # Collect all algo instances for unified reference points
    variant_algos = {}
    results = {}
    for variant in variants:
        aggregated, algo_instances = study.run_variant(variant)
        results[variant] = aggregated
        study.results[variant] = aggregated
        variant_algos[variant] = algo_instances

    # Recompute HV under unified reference points
    all_fronts = study._collect_fronts_from_algos(variant_algos)
    ref_points = build_fair_reference_points(all_fronts)

    print(f"\n{'='*80}")
    print("Recalculating HV with unified reference points")
    print(f"{'='*80}")
    for variant in variants:
        study._refresh_hv_with_ref(variant, variant_algos[variant], ref_points)

    study._normalize_hv()
    study._print_summary_table(variants)

    return results


def run_full_ablation(scenario: str = "medium", repeats: int = 5):
    study = AblationStudy(
        scenario_name=scenario,
        pop_size=80,
        max_generations=80,
        repeats=repeats,
        verbose=True,
        output_dir="ablation_results"
    )

    return study.run_all_variants()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="PFDM-CMOEA ablation study")
    parser.add_argument("--scenario", type=str, default="medium", 
                       choices=["small_low", "medium", "large_high", "high_heterogeneity", "security_sensitive"],
                       help="scenario to test")
    parser.add_argument("--repeats", type=int, default=5, help="number of repeats")
    parser.add_argument("--generations", type=int, default=80, help="max generations")
    parser.add_argument("--quick", action="store_true", help="quick ablation (5 core variants)")
    args = parser.parse_args()

    if args.quick:
        run_quick_ablation(scenario=args.scenario, repeats=args.repeats)
    else:
        run_full_ablation(scenario=args.scenario, repeats=args.repeats)
