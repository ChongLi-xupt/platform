# -*- coding: utf-8 -*-
"""
Comparison algorithms
Includes algorithms imported from pymoo and custom implementations
"""

import time
import numpy as np
from typing import List, Dict, Tuple, Optional, Any

from my_pfdm_cmoea3 import RegionConfig, Solution, EdgeComputingEvaluator, fast_nondominated_filter, set_seed, finite_array, dominates

# Try to import algorithms from pymoo
nsga3_available = False
mopso_available = False
try:
    from pymoo.algorithms.moo.nsga3 import NSGA3
    from pymoo.optimize import minimize
    from pymoo.core.problem import Problem
    from pymoo.core.termination import Termination
    nsga3_available = True
    
    # Try to import MOPSO
    try:
        from pymoo.algorithms.moo.mopso import MOPSO
        mopso_available = True
    except ImportError:
        print("Warning: MOPSO not available in this pymoo version")
        mopso_available = False
    
    class EdgeComputingProblem(Problem):
        """
        Convert the edge-computing problem into pymoo's problem format
        """
        def __init__(self, config: RegionConfig):
            self.config = config
            self.evaluator = EdgeComputingEvaluator(config)
            
            # Number of decision variables
            # One server per task (one-hot) + CPU allocation + bandwidth allocation
            n_tasks = config.n_tasks
            n_servers = config.n_servers
            
            # Binary variables: task assignment (n_tasks * n_servers)
            # Continuous variables: CPU and bandwidth allocation (n_tasks * n_servers * 2)
            n_var = n_tasks * n_servers * 3
            
            # Evaluate one test solution first to determine the true constraint count
            test_x = np.random.uniform(0, 1, n_var)
            test_offload = test_x[:n_tasks * n_servers].reshape(n_tasks, n_servers)
            for i in range(n_tasks):
                max_idx = np.argmax(test_offload[i])
                test_offload[i] = 0.0
                test_offload[i, max_idx] = 1.0
            test_cpu = test_x[n_tasks * n_servers:n_tasks * n_servers * 2].reshape(n_tasks, n_servers)
            test_bw = test_x[n_tasks * n_servers * 2:].reshape(n_tasks, n_servers)
            
            test_sol = Solution(test_offload, test_cpu, test_bw)
            test_sol = self.evaluator.evaluate(test_sol)
            
            # Use the actual constraint count
            n_constr = len(test_sol.constraints) if hasattr(test_sol, 'constraints') else 0
            
            super().__init__(
                n_var=n_var,
                n_obj=3,
                n_constr=n_constr,
                xl=0.0,
                xu=1.0
            )
        
        def _evaluate(self, X, out, *args, **kwargs):
            n_tasks = self.config.n_tasks
            n_servers = self.config.n_servers
            
            F = []
            G = []
            
            for x in X:
                # Decode decision variables
                offload_decisions = x[:n_tasks * n_servers].reshape(n_tasks, n_servers)
                cpu_allocation = x[n_tasks * n_servers:n_tasks * n_servers * 2].reshape(n_tasks, n_servers)
                bandwidth_allocation = x[n_tasks * n_servers * 2:].reshape(n_tasks, n_servers)
                
                # Ensure offload_decisions is one-hot encoded
                for i in range(n_tasks):
                    max_idx = np.argmax(offload_decisions[i])
                    offload_decisions[i] = 0.0
                    offload_decisions[i, max_idx] = 1.0
                
                # Ensure allocations are non-negative
                cpu_allocation = np.maximum(cpu_allocation, 0.0)
                bandwidth_allocation = np.maximum(bandwidth_allocation, 0.0)
                
                # Evaluate the solution
                sol = Solution(offload_decisions, cpu_allocation, bandwidth_allocation)
                sol = self.evaluator.evaluate(sol)
                
                F.append(sol.objectives.tolist())
                
                # Ensure the constraint count matches n_constr
                constraints = np.array(sol.constraints) if hasattr(sol, 'constraints') else np.array([])
                if len(constraints) < self.n_constr:
                    # Pad with zeros if too few constraints
                    constraints = np.pad(constraints, (0, self.n_constr - len(constraints)), mode='constant')
                elif len(constraints) > self.n_constr:
                    # Truncate if too many constraints
                    constraints = constraints[:self.n_constr]
                G.append(constraints.tolist())
            
            out["F"] = np.array(F)
            out["G"] = np.array(G)
except ImportError as e:
    print(f"Warning: pymoo not available, some algorithms will be disabled: {e}")
    nsga3_available = False
    mopso_available = False
    
    # Define placeholder classes
    class EdgeComputingProblem:
        pass
    class NSGA3:
        pass
    class MOPSO:
        pass
    class Termination:
        pass
    def minimize(*args, **kwargs):
        pass


class PymooWrapper:
    """
    Wrap a pymoo algorithm to fit the existing evaluation framework
    """
    def __init__(self, region_configs: List[RegionConfig], algorithm_name: str, pop_size=80, max_generations=100, verbose=False):
        self.region_configs = region_configs
        self.algorithm_name = algorithm_name
        self.pop_size = pop_size
        self.max_generations = max_generations
        self.verbose = verbose
        self.results = {}
    
    def run(self):
        # Check algorithm availability
        if self.algorithm_name == "NSGA3" and not nsga3_available:
            print(f"Error: NSGA3 requires pymoo which is not available or NSGA3 is not found")
            return {rid: [] for rid, _ in enumerate(self.region_configs)}
        elif self.algorithm_name == "MOPSO-CD" and not mopso_available:
            print(f"Error: MOPSO-CD requires pymoo which is not available or MOPSO is not found")
            return {rid: [] for rid, _ in enumerate(self.region_configs)}
        
        for idx, config in enumerate(self.region_configs):
            problem = EdgeComputingProblem(config)
            
            if self.algorithm_name == "NSGA3":
                # Manually build reference directions with fewer partitions
                from pymoo.util.ref_dirs import get_reference_directions
                ref_dirs = get_reference_directions("das-dennis", 3, n_partitions=6)
                # Set pop_size equal to the number of reference directions
                pop_size = len(ref_dirs)
                # NSGA3 requires pop_size >= #ref_dirs, usually even
                if pop_size % 2 != 0:
                    pop_size += 1
                print(f"NSGA3: pop_size={pop_size}, ref_dirs={len(ref_dirs)}")
                algorithm = NSGA3(pop_size=pop_size, ref_dirs=ref_dirs)
            elif self.algorithm_name == "MOPSO-CD":
                algorithm = MOPSO(pop_size=self.pop_size)
            else:
                raise ValueError(f"Unknown algorithm: {self.algorithm_name}")
            
            # Use the termination criterion matching the pymoo version
            try:
                from pymoo.termination import get_termination
                termination = get_termination("n_gen", self.max_generations)
            except ImportError:
                termination = Termination(max_gen=self.max_generations)
            
            start = time.time()
            res = minimize(problem, algorithm, termination, verbose=self.verbose)
            runtime = time.time() - start
            
            # Convert results into Solution objects
            solutions = []
            if res.X is not None:
                for i in range(len(res.X)):
                    x = res.X[i]
                    n_tasks = config.n_tasks
                    n_servers = config.n_servers
                    
                    offload_decisions = x[:n_tasks * n_servers].reshape(n_tasks, n_servers)
                    cpu_allocation = x[n_tasks * n_servers:n_tasks * n_servers * 2].reshape(n_tasks, n_servers)
                    bandwidth_allocation = x[n_tasks * n_servers * 2:].reshape(n_tasks, n_servers)
                    
                    # Ensure offload_decisions is one-hot encoded
                    for j in range(n_tasks):
                        max_idx = np.argmax(offload_decisions[j])
                        offload_decisions[j] = 0.0
                        offload_decisions[j, max_idx] = 1.0
                    
                    sol = Solution(offload_decisions, cpu_allocation, bandwidth_allocation)
                    sol = EdgeComputingEvaluator(config).evaluate(sol)
                    solutions.append(sol)
            
            self.results[idx] = solutions
        
        return self.results
    
    def summarize(self, ref_points=None, global_min=None, global_max=None):
        summary = {}
        for rid, solutions in self.results.items():
            feasible = [x for x in solutions if x.is_feasible and x.objectives is not None and finite_array(x.objectives)]
            nd = fast_nondominated_filter(feasible)
            
            # Compute HV (global normalization)
            def compute_hv(pop, ref_point=None):
                if len(pop) == 0:
                    return 0.0
                objs = np.array([ind.objectives for ind in pop], dtype=float)
                
                # Normalize with global min/max
                if global_min is not None and global_max is not None:
                    mins = global_min
                    ranges = global_max - global_min
                else:
                    mins = np.min(objs, axis=0)
                    ranges = np.max(objs, axis=0) - mins
                ranges[ranges < 1e-12] = 1.0  # avoid division by zero
                
                objs_normalized = (objs - mins) / ranges
                
                # Normalize reference points
                if ref_point is None:
                    ref = np.ones(objs.shape[1]) * 1.1
                else:
                    ref = (np.array(ref_point, dtype=float) - mins) / ranges
                    ref = np.maximum(ref, np.ones_like(ref) * 1.1)
                
                if np.any(ref <= np.min(objs_normalized, axis=0)):
                    ref = np.maximum(ref, np.max(objs_normalized, axis=0) * 1.05 + 0.05)
                
                # Minimum front-size guard: with <= 4 solutions HV is unreliable; return 0
                if len(objs_normalized) <= 4:
                    return 0.0
                
                # Normalize the reference point to [1,1,1] so HV lies in [0,1]
                normalized_ref = np.maximum(ref, np.ones(objs.shape[1]))
                
                if len(objs_normalized) == 1:
                    hv = float(np.prod(normalized_ref - objs_normalized[0]))
                    hv = hv / np.prod(normalized_ref)  # normalize to [0,1]
                    return 0.0 if not np.isfinite(hv) else np.clip(hv, 0.0, 1.0)
                
                samples = 4000
                pts = np.random.uniform(np.min(objs_normalized, axis=0), normalized_ref, size=(samples, objs_normalized.shape[1]))
                dominated_count = 0
                for p in pts:
                    if np.any(np.all(objs_normalized <= p, axis=1)):
                        dominated_count += 1
                # Compute HV and normalize it to [0,1]
                hv = float(dominated_count / samples)
                return 0.0 if not np.isfinite(hv) else np.clip(hv, 0.0, 1.0)
            
            ref = ref_points[rid] if (ref_points is not None and rid in ref_points) else None
            hv = compute_hv(nd, ref_point=ref)
            
            item = {
                "front_size": len(nd),
                "feasible_count": len(feasible),
                "pop_size": self.pop_size,
                "hv": hv,
                "igd_proxy": float("inf"),
            }
            if feasible:
                objs = np.array([ind.objectives for ind in feasible], dtype=float)
                item["delay_mean"] = float(np.mean(objs[:, 0]))
                item["energy_mean"] = float(np.mean(objs[:, 1]))
                item["risk_mean"] = float(np.mean(objs[:, 2]))
            else:
                item["delay_mean"] = np.nan
                item["energy_mean"] = np.nan
                item["risk_mean"] = np.nan
            summary[rid] = item
        return summary


class DRLOS_EMCMO:
    """
    DRLOS-EMCMO implementation (fixed version)
    Centralized actor-critic RL based multi-objective algorithm for edge computing
    Fixes:
    1. Corrected advantage update (proper Q-learning update)
    2. Improved policy-gradient update (softmax temperature and baseline subtraction)
    3. Added an experience-replay buffer for training stability
    4. Correct weighting of the multi-objective reward
    """
    def __init__(self, region_configs: List[RegionConfig], pop_size=80, max_generations=100, verbose=False):
        self.region_configs = region_configs
        self.pop_size = pop_size
        self.max_generations = max_generations
        self.verbose = verbose
        self.evaluators = {rid: EdgeComputingEvaluator(config) for rid, config in enumerate(region_configs)}
        self.results = {}
        self.alpha = 0.1  # Q learning rate (reduced)
        self.gamma = 0.98  # discount factor (increased)
        self.epsilon = 0.2  # epsilon-greedy rate (reduced)
        self.epsilon_decay = 0.995  # exploration decay
        self.temperature = 1.0  # softmax temperature
        self.temperature_decay = 0.995  # temperature decay
    
    def run(self):
        for rid, config in enumerate(self.region_configs):
            evaluator = self.evaluators[rid]
            
            # Initialize the Q table
            Q_values = np.zeros((config.n_tasks, config.n_servers))
            
            # Initialize the policy
            policy = np.ones((config.n_tasks, config.n_servers)) / config.n_servers
            
            # Experience-replay buffer
            replay_buffer = []
            buffer_size = 100
            
            # Initialize the population - improved: try to generate feasible solutions
            population = []
            attempts_per_solution = 50  # up to 50 attempts per solution
            
            for _ in range(self.pop_size):
                best_sol = None
                best_violation = float('inf')
                
                for attempt in range(attempts_per_solution):
                    x = np.zeros((config.n_tasks, config.n_servers))
                    cpu = np.zeros_like(x, dtype=float)
                    bw = np.zeros_like(x, dtype=float)
                    
                    for i in range(config.n_tasks):
                        server = np.random.randint(config.n_servers)
                        x[i, server] = 1
                        # Use small resource allocations to increase feasibility
                        cpu[i, server] = np.random.uniform(0.05, config.cpu_capacities[server] * 0.15)
                        bw[i, server] = np.random.uniform(0.05, config.bandwidth_capacities[server] * 0.15)
                    
                    sol = Solution(x, cpu, bw)
                    sol = evaluator.evaluate(sol)
                    
                    if sol.is_feasible:
                        best_sol = sol
                        break
                    elif sol.constraint_violation < best_violation:
                        best_violation = sol.constraint_violation
                        best_sol = sol
                
                if best_sol is not None:
                    population.append(best_sol)
            
            # If the population is too small, top up with random solutions
            while len(population) < self.pop_size:
                x = np.zeros((config.n_tasks, config.n_servers))
                cpu = np.zeros_like(x, dtype=float)
                bw = np.zeros_like(x, dtype=float)
                
                for i in range(config.n_tasks):
                    server = np.random.randint(config.n_servers)
                    x[i, server] = 1
                    cpu[i, server] = np.random.uniform(0.05, config.cpu_capacities[server] * 0.2)
                    bw[i, server] = np.random.uniform(0.05, config.bandwidth_capacities[server] * 0.2)
                
                sol = Solution(x, cpu, bw)
                sol = evaluator.evaluate(sol)
                population.append(sol)
            
            # Evolution loop
            for gen in range(self.max_generations):
                # Collect trajectories and rewards - improved: constraint penalty
                trajectories = []
                for sol in population:
                    if sol.is_feasible and sol.objectives is not None and finite_array(sol.objectives):
                        # Feasible solution: multi-objective reward
                        objs = sol.objectives
                        delay_norm = objs[0] / max(1.0, config.n_tasks * 0.1)
                        energy_norm = objs[1] / max(1.0, np.sum(config.cpu_capacities) * 0.1)
                        risk_norm = objs[2]
                        reward = -(0.4 * delay_norm + 0.3 * energy_norm + 0.3 * risk_norm)
                    else:
                        # Infeasible solution: constraint violation as negative reward
                        reward = -10.0 * sol.constraint_violation
                    
                    for i in range(config.n_tasks):
                        server = int(np.argmax(sol.offload_decisions[i]))
                        trajectories.append((i, server, reward, sol.is_feasible))
                
                # Update the replay buffer
                replay_buffer.extend(trajectories)
                if len(replay_buffer) > buffer_size:
                    replay_buffer = replay_buffer[-buffer_size:]
                
                # Update Q values via experience replay
                if len(replay_buffer) > 10:
                    sample_indices = np.random.choice(len(replay_buffer), min(20, len(replay_buffer)), replace=False)
                    for idx in sample_indices:
                        i, server, reward, feasible = replay_buffer[idx]
                        current_q = Q_values[i, server]
                        future_q = np.max(Q_values[i]) if gen > 0 else 0.0
                        Q_values[i, server] = current_q + self.alpha * (reward + self.gamma * future_q - current_q)
                
                # Policy update
                for i in range(config.n_tasks):
                    q_vals = Q_values[i]
                    baseline = np.mean(q_vals)
                    adjusted_q = (q_vals - baseline) / max(1e-9, np.std(q_vals))
                    exp_q = np.exp((adjusted_q - np.max(adjusted_q)) / max(0.01, self.temperature))
                    policy[i] = exp_q / np.sum(exp_q)
                
                # Generate the new population
                new_population = []
                while len(new_population) < self.pop_size:
                    x = np.zeros((config.n_tasks, config.n_servers))
                    cpu = np.zeros_like(x, dtype=float)
                    bw = np.zeros_like(x, dtype=float)
                    
                    for i in range(config.n_tasks):
                        if np.random.rand() < self.epsilon * (1 - gen / max(1, self.max_generations)):
                            server = np.random.randint(config.n_servers)
                        else:
                            server = int(np.random.choice(config.n_servers, p=policy[i]))
                        
                        x[i, server] = 1
                        cpu[i, server] = np.random.uniform(0.05, config.cpu_capacities[server] * 0.2)
                        bw[i, server] = np.random.uniform(0.05, config.bandwidth_capacities[server] * 0.2)
                    
                    sol = Solution(x, cpu, bw)
                    sol = evaluator.evaluate(sol)
                    new_population.append(sol)
                
                # Elitism
                combined = population + new_population
                feasible = [x for x in combined if x.is_feasible and x.objectives is not None and finite_array(x.objectives)]
                
                if len(feasible) == 0:
                    population = sorted(combined, key=lambda x: x.constraint_violation)[:self.pop_size]
                else:
                    from my_pfdm_cmoea3 import fast_nondominated_filter
                    nd = fast_nondominated_filter(feasible)
                    if len(nd) >= self.pop_size:
                        np.random.shuffle(nd)
                        population = nd[:self.pop_size]
                    else:
                        population = nd + feasible[:self.pop_size - len(nd)]
                
                # Decay parameters
                self.epsilon *= self.epsilon_decay
                self.temperature *= self.temperature_decay
            
            self.results[rid] = population
        
        return self.results
    
    def summarize(self, ref_points=None, global_min=None, global_max=None):
        summary = {}
        for rid, solutions in self.results.items():
            feasible = [x for x in solutions if x.is_feasible and x.objectives is not None and finite_array(x.objectives)]
            nd = fast_nondominated_filter(feasible)
            
            # Compute HV (global normalization)
            def compute_hv(pop, ref_point=None):
                if len(pop) == 0:
                    return 0.0
                objs = np.array([ind.objectives for ind in pop], dtype=float)
                
                # Normalize with global min/max
                if global_min is not None and global_max is not None:
                    mins = global_min
                    ranges = global_max - global_min
                else:
                    mins = np.min(objs, axis=0)
                    ranges = np.max(objs, axis=0) - mins
                ranges[ranges < 1e-12] = 1.0  # avoid division by zero
                
                objs_normalized = (objs - mins) / ranges
                
                # Normalize reference points
                if ref_point is None:
                    ref = np.ones(objs.shape[1]) * 1.1
                else:
                    ref = (np.array(ref_point, dtype=float) - mins) / ranges
                    ref = np.maximum(ref, np.ones_like(ref) * 1.1)
                
                if np.any(ref <= np.min(objs_normalized, axis=0)):
                    ref = np.maximum(ref, np.max(objs_normalized, axis=0) * 1.05 + 0.05)
                
                # Minimum front-size guard: with <= 4 solutions HV is unreliable; return 0
                if len(objs_normalized) <= 4:
                    return 0.0
                
                # Normalize the reference point to [1,1,1] so HV lies in [0,1]
                normalized_ref = np.maximum(ref, np.ones(objs.shape[1]))
                
                if len(objs_normalized) == 1:
                    hv = float(np.prod(normalized_ref - objs_normalized[0]))
                    hv = hv / np.prod(normalized_ref)  # normalize to [0,1]
                    return 0.0 if not np.isfinite(hv) else np.clip(hv, 0.0, 1.0)
                
                samples = 4000
                pts = np.random.uniform(np.min(objs_normalized, axis=0), normalized_ref, size=(samples, objs_normalized.shape[1]))
                dominated_count = 0
                for p in pts:
                    if np.any(np.all(objs_normalized <= p, axis=1)):
                        dominated_count += 1
                # Compute HV and normalize it to [0,1]
                hv = float(dominated_count / samples)
                return 0.0 if not np.isfinite(hv) else np.clip(hv, 0.0, 1.0)
            
            ref = ref_points[rid] if (ref_points is not None and rid in ref_points) else None
            hv = compute_hv(nd, ref_point=ref)
            
            item = {
                "front_size": len(nd),
                "feasible_count": len(feasible),
                "pop_size": self.pop_size,
                "hv": hv,
                "igd_proxy": float("inf"),
            }
            if feasible:
                objs = np.array([ind.objectives for ind in feasible], dtype=float)
                item["delay_mean"] = float(np.mean(objs[:, 0]))
                item["energy_mean"] = float(np.mean(objs[:, 1]))
                item["risk_mean"] = float(np.mean(objs[:, 2]))
            else:
                item["delay_mean"] = np.nan
                item["energy_mean"] = np.nan
                item["risk_mean"] = np.nan
            summary[rid] = item
        return summary


class IMTCMO:
    """
    IMTCMO implementation
    Improved multi-objective tabu search
    Key features: tabu-list management, aspiration criterion, diversified neighborhood search, elitism
    """
    def __init__(self, region_configs: List[RegionConfig], pop_size=80, max_generations=100, verbose=False):
        self.region_configs = region_configs
        self.pop_size = pop_size
        self.max_generations = max_generations
        self.verbose = verbose
        self.evaluators = {rid: EdgeComputingEvaluator(config) for rid, config in enumerate(region_configs)}
        self.results = {}
        self.tabu_list_size = 15  # tabu-list size
        self.diversification_freq = 10  # diversification frequency
    
    def _hash_solution(self, sol):
        """Hash representation of a solution for the tabu list"""
        return tuple(tuple(tuple(row) for row in sol.offload_decisions.astype(int)))
    
    def run(self):
        for rid, config in enumerate(self.region_configs):
            evaluator = self.evaluators[rid]
            
            # Initialize the population
            population = []
            for _ in range(self.pop_size):
                x = np.zeros((config.n_tasks, config.n_servers))
                for i in range(config.n_tasks):
                    x[i, np.random.randint(config.n_servers)] = 1
                
                cpu = np.zeros_like(x, dtype=float)
                bw = np.zeros_like(x, dtype=float)
                
                for i in range(config.n_tasks):
                    k = int(np.argmax(x[i]))
                    cpu[i, k] = np.random.uniform(0.1, config.cpu_capacities[k] * 0.3)
                    bw[i, k] = np.random.uniform(0.1, config.bandwidth_capacities[k] * 0.3)
                
                sol = Solution(x, cpu, bw)
                sol = evaluator.evaluate(sol)
                population.append(sol)
            
            # Initialize the tabu list
            tabu_list = []
            
            # Evolution loop
            for gen in range(self.max_generations):
                new_population = []
                global_best = None
                
                for sol in population:
                    # Generate neighboring solutions
                    neighbors = []
                    num_neighbors = 10  # enlarged neighborhood
                    
                    for _ in range(num_neighbors):
                        neighbor_x = sol.offload_decisions.copy()
                        neighbor_cpu = sol.cpu_allocation.copy()
                        neighbor_bw = sol.bandwidth_allocation.copy()
                        
                        # Diversified neighborhood search
                        if np.random.rand() < 0.3:
                            # Single-task reassignment
                            i = np.random.randint(config.n_tasks)
                            neighbor_x[i, :] = 0
                            new_server = np.random.randint(config.n_servers)
                            neighbor_x[i, new_server] = 1
                        elif np.random.rand() < 0.6:
                            # Swap the server assignment of two tasks
                            i, j = np.random.choice(config.n_tasks, 2, replace=False)
                            server_i = int(np.argmax(neighbor_x[i]))
                            server_j = int(np.argmax(neighbor_x[j]))
                            neighbor_x[i, :] = 0
                            neighbor_x[j, :] = 0
                            neighbor_x[i, server_j] = 1
                            neighbor_x[j, server_i] = 1
                        else:
                            # Multi-task reassignment
                            num_changes = np.random.randint(1, min(4, config.n_tasks))
                            tasks = np.random.choice(config.n_tasks, num_changes, replace=False)
                            for i in tasks:
                                neighbor_x[i, :] = 0
                                new_server = np.random.randint(config.n_servers)
                                neighbor_x[i, new_server] = 1
                        
                        # Update resource allocation
                        for i in range(config.n_tasks):
                            for k in range(config.n_servers):
                                if neighbor_x[i, k] > 0.5:
                                    neighbor_cpu[i, k] = np.random.uniform(0.1, config.cpu_capacities[k] * 0.3)
                                    neighbor_bw[i, k] = np.random.uniform(0.1, config.bandwidth_capacities[k] * 0.3)
                                else:
                                    neighbor_cpu[i, k] = 0.0
                                    neighbor_bw[i, k] = 0.0
                        
                        neighbor_sol = Solution(neighbor_x, neighbor_cpu, neighbor_bw)
                        neighbor_sol = evaluator.evaluate(neighbor_sol)
                        neighbors.append(neighbor_sol)
                    
                    # Tabu-search selection
                    all_candidates = [sol] + neighbors
                    feasible = [x for x in all_candidates if x.is_feasible and x.objectives is not None and finite_array(x.objectives)]
                    
                    if feasible:
                        # Apply tabu-list filtering
                        filtered = []
                        for cand in feasible:
                            cand_hash = self._hash_solution(cand)
                            # Check tabu membership
                            if cand_hash not in tabu_list:
                                filtered.append(cand)
                            else:
                                # Aspiration: allow a tabu solution if good enough
                                if global_best is None or dominates(cand.objectives, global_best.objectives):
                                    filtered.append(cand)
                        
                        if filtered:
                            nd = fast_nondominated_filter(filtered)
                            # Crowding-distance selection
                            def crowding_distance(pop):
                                if len(pop) <= 2:
                                    for ind in pop:
                                        ind.crowding_distance = 1e9
                                    return pop
                                for ind in pop:
                                    ind.crowding_distance = 0.0
                                objs = np.array([ind.objectives for ind in pop], dtype=float)
                                m = objs.shape[1]
                                for j in range(m):
                                    idx = np.argsort(objs[:, j])
                                    pop[idx[0]].crowding_distance = 1e9
                                    pop[idx[-1]].crowding_distance = 1e9
                                    fmin = objs[idx[0], j]
                                    fmax = objs[idx[-1], j]
                                    if abs(fmax - fmin) < 1e-12:
                                        continue
                                    for k in range(1, len(pop) - 1):
                                        pop[idx[k]].crowding_distance += (objs[idx[k + 1], j] - objs[idx[k - 1], j]) / (fmax - fmin + 1e-12)
                                return pop
                            nd = crowding_distance(nd)
                            best = max(nd, key=lambda x: x.crowding_distance)
                        else:
                            # All feasible neighbors are tabu: take the best
                            nd = fast_nondominated_filter(feasible)
                            best = min(nd, key=lambda x: np.sum(x.objectives))
                    else:
                        best = min(all_candidates, key=lambda x: x.constraint_violation)
                    
                    # Update the tabu list
                    best_hash = self._hash_solution(best)
                    if best_hash not in tabu_list:
                        tabu_list.append(best_hash)
                    if len(tabu_list) > self.tabu_list_size:
                        tabu_list.pop(0)
                    
                    # Update the global best
                    if global_best is None or (best.is_feasible and dominates(best.objectives, global_best.objectives)):
                        global_best = best
                    
                    new_population.append(best)
                
                # Diversification
                if gen % self.diversification_freq == 0:
                    # Randomly replace part of the population
                    num_diversify = int(self.pop_size * 0.2)
                    for i in range(num_diversify):
                        x = np.zeros((config.n_tasks, config.n_servers))
                        for j in range(config.n_tasks):
                            x[j, np.random.randint(config.n_servers)] = 1
                        
                        cpu = np.zeros_like(x, dtype=float)
                        bw = np.zeros_like(x, dtype=float)
                        for j in range(config.n_tasks):
                            k = int(np.argmax(x[j]))
                            cpu[j, k] = np.random.uniform(0.1, config.cpu_capacities[k] * 0.3)
                            bw[j, k] = np.random.uniform(0.1, config.bandwidth_capacities[k] * 0.3)
                        
                        sol = Solution(x, cpu, bw)
                        sol = evaluator.evaluate(sol)
                        new_population[i] = sol
                
                population = new_population
            
            self.results[rid] = population
        
        return self.results
    
    def summarize(self, ref_points=None, global_min=None, global_max=None):
        summary = {}
        for rid, solutions in self.results.items():
            feasible = [x for x in solutions if x.is_feasible and x.objectives is not None and finite_array(x.objectives)]
            nd = fast_nondominated_filter(feasible)
            
            # Compute HV (global normalization)
            def compute_hv(pop, ref_point=None):
                if len(pop) == 0:
                    return 0.0
                objs = np.array([ind.objectives for ind in pop], dtype=float)
                
                # Normalize with global min/max
                if global_min is not None and global_max is not None:
                    mins = global_min
                    ranges = global_max - global_min
                else:
                    mins = np.min(objs, axis=0)
                    ranges = np.max(objs, axis=0) - mins
                ranges[ranges < 1e-12] = 1.0  # avoid division by zero
                
                objs_normalized = (objs - mins) / ranges
                
                # Normalize reference points
                if ref_point is None:
                    ref = np.ones(objs.shape[1]) * 1.1
                else:
                    ref = (np.array(ref_point, dtype=float) - mins) / ranges
                    ref = np.maximum(ref, np.ones_like(ref) * 1.1)
                
                if np.any(ref <= np.min(objs_normalized, axis=0)):
                    ref = np.maximum(ref, np.max(objs_normalized, axis=0) * 1.05 + 0.05)
                
                # Minimum front-size guard: with <= 4 solutions HV is unreliable; return 0
                if len(objs_normalized) <= 4:
                    return 0.0
                
                # Normalize the reference point to [1,1,1] so HV lies in [0,1]
                normalized_ref = np.maximum(ref, np.ones(objs.shape[1]))
                
                if len(objs_normalized) == 1:
                    hv = float(np.prod(normalized_ref - objs_normalized[0]))
                    hv = hv / np.prod(normalized_ref)  # normalize to [0,1]
                    return 0.0 if not np.isfinite(hv) else np.clip(hv, 0.0, 1.0)
                
                samples = 4000
                pts = np.random.uniform(np.min(objs_normalized, axis=0), normalized_ref, size=(samples, objs_normalized.shape[1]))
                dominated_count = 0
                for p in pts:
                    if np.any(np.all(objs_normalized <= p, axis=1)):
                        dominated_count += 1
                # Compute HV and normalize it to [0,1]
                hv = float(dominated_count / samples)
                return 0.0 if not np.isfinite(hv) else np.clip(hv, 0.0, 1.0)
            
            ref = ref_points[rid] if (ref_points is not None and rid in ref_points) else None
            hv = compute_hv(nd, ref_point=ref)
            
            item = {
                "front_size": len(nd),
                "feasible_count": len(feasible),
                "pop_size": self.pop_size,
                "hv": hv,
                "igd_proxy": float("inf"),
            }
            if feasible:
                objs = np.array([ind.objectives for ind in feasible], dtype=float)
                item["delay_mean"] = float(np.mean(objs[:, 0]))
                item["energy_mean"] = float(np.mean(objs[:, 1]))
                item["risk_mean"] = float(np.mean(objs[:, 2]))
            else:
                item["delay_mean"] = np.nan
                item["energy_mean"] = np.nan
                item["risk_mean"] = np.nan
            summary[rid] = item
        return summary


class IMTCMO_BS:
    """
    IMTCMO-BS implementation (fixed version v2)
    Improved IMTCMO with a boundary-search strategy
    Fixes:
    1. Keeps the original effective neighborhood strategies (bidirectional and boundary search)
    2. Adds a constraint-repair mechanism
    3. Lowers the boundary exploration rate (0.3 -> 0.2)
    4. Improves elite retention
    """
    def __init__(self, region_configs: List[RegionConfig], pop_size=80, max_generations=100, verbose=False):
        self.region_configs = region_configs
        self.pop_size = pop_size
        self.max_generations = max_generations
        self.verbose = verbose
        self.evaluators = {rid: EdgeComputingEvaluator(config) for rid, config in enumerate(region_configs)}
        self.results = {}
        self.tabu_list_size = 12  # tabu-list size
        self.boundary_exploration_rate = 0.2  # boundary exploration rate (reduced)
    
    def _hash_solution(self, sol):
        """Hash representation of a solution for the tabu list"""
        return tuple(tuple(tuple(row) for row in sol.offload_decisions.astype(int)))
    
    def _repair_solution(self, sol, config, evaluator):
        """Constraint-repair mechanism"""
        if sol.is_feasible:
            return sol
        
        x = sol.offload_decisions.copy()
        cpu = sol.cpu_allocation.copy()
        bw = sol.bandwidth_allocation.copy()
        
        for k in range(config.n_servers):
            total_cpu = np.sum(cpu[:, k])
            total_bw = np.sum(bw[:, k])
            
            if total_cpu > config.cpu_capacities[k] * 0.95:
                scale = (config.cpu_capacities[k] * 0.95) / (total_cpu + 1e-9)
                for i in range(config.n_tasks):
                    if x[i, k] > 0.5:
                        cpu[i, k] *= scale
            
            if total_bw > config.bandwidth_capacities[k] * 0.95:
                scale = (config.bandwidth_capacities[k] * 0.95) / (total_bw + 1e-9)
                for i in range(config.n_tasks):
                    if x[i, k] > 0.5:
                        bw[i, k] *= scale
        
        repaired = Solution(x, cpu, bw)
        repaired = evaluator.evaluate(repaired)
        return repaired
    
    def run(self):
        for rid, config in enumerate(self.region_configs):
            evaluator = self.evaluators[rid]
            
            # Initialize the population
            population = []
            for _ in range(self.pop_size):
                x = np.zeros((config.n_tasks, config.n_servers))
                cpu = np.zeros_like(x, dtype=float)
                bw = np.zeros_like(x, dtype=float)
                
                for i in range(config.n_tasks):
                    # Boundary initialization strategy
                    if np.random.rand() < self.boundary_exploration_rate:
                        server = 0 if np.random.rand() < 0.5 else config.n_servers - 1
                    else:
                        server = np.random.randint(config.n_servers)
                    
                    x[i, server] = 1
                    cpu[i, server] = np.random.uniform(0.1, config.cpu_capacities[server] * 0.25)
                    bw[i, server] = np.random.uniform(0.1, config.bandwidth_capacities[server] * 0.25)
                
                sol = Solution(x, cpu, bw)
                sol = evaluator.evaluate(sol)
                if not sol.is_feasible:
                    sol = self._repair_solution(sol, config, evaluator)
                population.append(sol)
            
            # Initialize the tabu list
            tabu_list = []
            
            # Evolution loop
            for gen in range(self.max_generations):
                current_tabu_size = min(25, int(self.tabu_list_size + gen * 0.08))
                
                new_population = []
                elite_solutions = []
                
                for sol in population:
                    # Generate neighboring solutions
                    neighbors = []
                    num_neighbors = 10
                    
                    for _ in range(num_neighbors):
                        neighbor_x = sol.offload_decisions.copy()
                        neighbor_cpu = sol.cpu_allocation.copy()
                        neighbor_bw = sol.bandwidth_allocation.copy()
                        
                        # Use the original effective search strategies
                        if np.random.rand() < 0.35:
                            # Boundary search
                            i = np.random.randint(config.n_tasks)
                            neighbor_x[i, :] = 0
                            server = 0 if np.random.rand() < 0.5 else config.n_servers - 1
                            neighbor_x[i, server] = 1
                        elif np.random.rand() < 0.65:
                            # Interior search: swap adjacent servers
                            i = np.random.randint(config.n_tasks)
                            current_server = int(np.argmax(neighbor_x[i]))
                            if current_server == 0:
                                new_server = 1
                            elif current_server == config.n_servers - 1:
                                new_server = config.n_servers - 2
                            else:
                                new_server = current_server + (1 if np.random.rand() < 0.5 else -1)
                            neighbor_x[i, :] = 0
                            neighbor_x[i, new_server] = 1
                        else:
                            # Random search
                            i = np.random.randint(config.n_tasks)
                            neighbor_x[i, :] = 0
                            neighbor_x[i, np.random.randint(config.n_servers)] = 1
                        
                        # Update resource allocation
                        for task in range(config.n_tasks):
                            for k in range(config.n_servers):
                                if neighbor_x[task, k] > 0.5:
                                    neighbor_cpu[task, k] = np.random.uniform(0.1, config.cpu_capacities[k] * 0.25)
                                    neighbor_bw[task, k] = np.random.uniform(0.1, config.bandwidth_capacities[k] * 0.25)
                                else:
                                    neighbor_cpu[task, k] = 0.0
                                    neighbor_bw[task, k] = 0.0
                        
                        neighbor_sol = Solution(neighbor_x, neighbor_cpu, neighbor_bw)
                        neighbor_sol = evaluator.evaluate(neighbor_sol)
                        if not neighbor_sol.is_feasible:
                            neighbor_sol = self._repair_solution(neighbor_sol, config, evaluator)
                        neighbors.append(neighbor_sol)
                    
                    # Local refinement of elite solutions (lower frequency)
                    if sol.is_feasible and np.random.rand() < 0.1:
                        for _ in range(2):
                            refined_x = sol.offload_decisions.copy()
                            refined_cpu = sol.cpu_allocation.copy()
                            refined_bw = sol.bandwidth_allocation.copy()
                            
                            for i in range(config.n_tasks):
                                k = int(np.argmax(refined_x[i]))
                                delta_cpu = np.random.uniform(-0.03, 0.03) * config.cpu_capacities[k]
                                delta_bw = np.random.uniform(-0.03, 0.03) * config.bandwidth_capacities[k]
                                refined_cpu[i, k] = max(0.01, min(config.cpu_capacities[k] * 0.95, refined_cpu[i, k] + delta_cpu))
                                refined_bw[i, k] = max(0.01, min(config.bandwidth_capacities[k] * 0.95, refined_bw[i, k] + delta_bw))
                            
                            refined_sol = Solution(refined_x, refined_cpu, refined_bw)
                            refined_sol = evaluator.evaluate(refined_sol)
                            if not refined_sol.is_feasible:
                                refined_sol = self._repair_solution(refined_sol, config, evaluator)
                            neighbors.append(refined_sol)
                    
                    # Tabu-search selection
                    all_candidates = [sol] + neighbors
                    feasible = [x for x in all_candidates if x.is_feasible and x.objectives is not None and finite_array(x.objectives)]
                    
                    if feasible:
                        filtered = []
                        for cand in feasible:
                            cand_hash = self._hash_solution(cand)
                            if cand_hash not in tabu_list:
                                filtered.append(cand)
                            else:
                                if not elite_solutions or any(dominates(cand.objectives, e.objectives) for e in elite_solutions if e.objectives is not None):
                                    filtered.append(cand)
                        
                        if filtered:
                            nd = fast_nondominated_filter(filtered)
                            def crowding_distance(pop):
                                if len(pop) <= 2:
                                    for ind in pop:
                                        ind.crowding_distance = 1e9
                                    return pop
                                for ind in pop:
                                    ind.crowding_distance = 0.0
                                objs = np.array([ind.objectives for ind in pop], dtype=float)
                                m = objs.shape[1]
                                for j in range(m):
                                    idx = np.argsort(objs[:, j])
                                    pop[idx[0]].crowding_distance = 1e9
                                    pop[idx[-1]].crowding_distance = 1e9
                                    fmin = objs[idx[0], j]
                                    fmax = objs[idx[-1], j]
                                    if abs(fmax - fmin) < 1e-12:
                                        continue
                                    for k in range(1, len(pop) - 1):
                                        pop[idx[k]].crowding_distance += (objs[idx[k + 1], j] - objs[idx[k - 1], j]) / (fmax - fmin + 1e-12)
                                return pop
                            nd = crowding_distance(nd)
                            best = max(nd, key=lambda x: x.crowding_distance)
                        else:
                            nd = fast_nondominated_filter(feasible)
                            best = min(nd, key=lambda x: np.sum(x.objectives))
                    else:
                        best = min(all_candidates, key=lambda x: x.constraint_violation)
                    
                    # Update the tabu list
                    best_hash = self._hash_solution(best)
                    if best_hash not in tabu_list:
                        tabu_list.append(best_hash)
                    if len(tabu_list) > current_tabu_size:
                        tabu_list.pop(0)
                    
                    if best.is_feasible:
                        elite_solutions.append(best)
                    
                    new_population.append(best)
                
                # Elitism
                if elite_solutions:
                    nd_elite = fast_nondominated_filter(elite_solutions)
                    num_elite = min(3, len(nd_elite))
                    new_population = sorted(new_population, key=lambda x: (not x.is_feasible, np.sum(x.objectives) if x.is_feasible and x.objectives is not None else float('inf')))
                    new_population[:num_elite] = nd_elite[:num_elite]
                
                population = new_population
            
            self.results[rid] = population
        
        return self.results
    
    def summarize(self, ref_points=None, global_min=None, global_max=None):
        summary = {}
        for rid, solutions in self.results.items():
            feasible = [x for x in solutions if x.is_feasible and x.objectives is not None and finite_array(x.objectives)]
            nd = fast_nondominated_filter(feasible)
            
            # Compute HV (global normalization)
            def compute_hv(pop, ref_point=None):
                if len(pop) == 0:
                    return 0.0
                objs = np.array([ind.objectives for ind in pop], dtype=float)
                
                # Normalize with global min/max
                if global_min is not None and global_max is not None:
                    mins = global_min
                    ranges = global_max - global_min
                else:
                    mins = np.min(objs, axis=0)
                    ranges = np.max(objs, axis=0) - mins
                ranges[ranges < 1e-12] = 1.0  # avoid division by zero
                
                objs_normalized = (objs - mins) / ranges
                
                # Normalize reference points
                if ref_point is None:
                    ref = np.ones(objs.shape[1]) * 1.1
                else:
                    ref = (np.array(ref_point, dtype=float) - mins) / ranges
                    ref = np.maximum(ref, np.ones_like(ref) * 1.1)
                
                if np.any(ref <= np.min(objs_normalized, axis=0)):
                    ref = np.maximum(ref, np.max(objs_normalized, axis=0) * 1.05 + 0.05)
                
                # Minimum front-size guard: with <= 4 solutions HV is unreliable; return 0
                if len(objs_normalized) <= 4:
                    return 0.0
                
                # Normalize the reference point to [1,1,1] so HV lies in [0,1]
                normalized_ref = np.maximum(ref, np.ones(objs.shape[1]))
                
                if len(objs_normalized) == 1:
                    hv = float(np.prod(normalized_ref - objs_normalized[0]))
                    hv = hv / np.prod(normalized_ref)  # normalize to [0,1]
                    return 0.0 if not np.isfinite(hv) else np.clip(hv, 0.0, 1.0)
                
                samples = 4000
                pts = np.random.uniform(np.min(objs_normalized, axis=0), normalized_ref, size=(samples, objs_normalized.shape[1]))
                dominated_count = 0
                for p in pts:
                    if np.any(np.all(objs_normalized <= p, axis=1)):
                        dominated_count += 1
                # Compute HV and normalize it to [0,1]
                hv = float(dominated_count / samples)
                return 0.0 if not np.isfinite(hv) else np.clip(hv, 0.0, 1.0)
            
            ref = ref_points[rid] if (ref_points is not None and rid in ref_points) else None
            hv = compute_hv(nd, ref_point=ref)
            
            item = {
                "front_size": len(nd),
                "feasible_count": len(feasible),
                "pop_size": self.pop_size,
                "hv": hv,
                "igd_proxy": float("inf"),
            }
            if feasible:
                objs = np.array([ind.objectives for ind in feasible], dtype=float)
                item["delay_mean"] = float(np.mean(objs[:, 0]))
                item["energy_mean"] = float(np.mean(objs[:, 1]))
                item["risk_mean"] = float(np.mean(objs[:, 2]))
            else:
                item["delay_mean"] = np.nan
                item["energy_mean"] = np.nan
                item["risk_mean"] = np.nan
            summary[rid] = item
        return summary


class MTDMS:
    """
    MTDMS implementation
    Multi-task decomposition based multi-objective algorithm
    Key features: task-group decomposition, sub-task co-optimization, dynamic task assignment, resource-aware decomposition
    """
    def __init__(self, region_configs: List[RegionConfig], pop_size=80, max_generations=100, verbose=False):
        self.region_configs = region_configs
        self.pop_size = pop_size
        self.max_generations = max_generations
        self.verbose = verbose
        self.evaluators = {rid: EdgeComputingEvaluator(config) for rid, config in enumerate(region_configs)}
        self.results = {}
        self.group_size = 3  # tasks per group
    
    def run(self):
        for rid, config in enumerate(self.region_configs):
            evaluator = self.evaluators[rid]
            
            # Initialize the population
            population = []
            for _ in range(self.pop_size):
                x = np.zeros((config.n_tasks, config.n_servers))
                cpu = np.zeros_like(x, dtype=float)
                bw = np.zeros_like(x, dtype=float)
                
                for i in range(config.n_tasks):
                    x[i, np.random.randint(config.n_servers)] = 1
                    k = int(np.argmax(x[i]))
                    cpu[i, k] = np.random.uniform(0.1, config.cpu_capacities[k] * 0.3)
                    bw[i, k] = np.random.uniform(0.1, config.bandwidth_capacities[k] * 0.3)
                
                sol = Solution(x, cpu, bw)
                sol = evaluator.evaluate(sol)
                population.append(sol)
            
            # Evolution loop
            for gen in range(self.max_generations):
                new_population = []
                
                for sol in population:
                    candidates = [sol]
                    
                    # Multi-task decomposition strategies
                    # Strategy 1: resource-load-based task grouping
                    if np.random.rand() < 0.5:
                        # Compute per-server load
                        server_load = np.zeros(config.n_servers)
                        for i in range(config.n_tasks):
                            server = int(np.argmax(sol.offload_decisions[i]))
                            server_load[server] += sol.cpu_allocation[i, server] + sol.bandwidth_allocation[i, server]
                        
                        # Reassign tasks on the most loaded server
                        overloaded_server = int(np.argmax(server_load))
                        tasks_on_server = [i for i in range(config.n_tasks) if sol.offload_decisions[i, overloaded_server] > 0.5]
                        
                        if tasks_on_server:
                            # Group tasks and reassign them
                            num_groups = min(self.group_size, len(tasks_on_server))
                            for _ in range(num_groups):
                                group = np.random.choice(tasks_on_server, min(2, len(tasks_on_server)), replace=False)
                                new_x = sol.offload_decisions.copy()
                                new_cpu = sol.cpu_allocation.copy()
                                new_bw = sol.bandwidth_allocation.copy()
                                
                                for i in group:
                                    new_x[i, :] = 0
                                    # Pick the least loaded server
                                    target_server = int(np.argmin(server_load))
                                    new_x[i, target_server] = 1
                                    server_load[overloaded_server] -= sol.cpu_allocation[i, overloaded_server] + sol.bandwidth_allocation[i, overloaded_server]
                                    server_load[target_server] += 1  # projected load
                            
                                    new_cpu[i, target_server] = np.random.uniform(0.1, config.cpu_capacities[target_server] * 0.3)
                                    new_bw[i, target_server] = np.random.uniform(0.1, config.bandwidth_capacities[target_server] * 0.3)
                            
                                group_sol = Solution(new_x, new_cpu, new_bw)
                                group_sol = evaluator.evaluate(group_sol)
                                candidates.append(group_sol)
                    
                    # Strategy 2: random-group optimization
                    if np.random.rand() < 0.6:
                        # Randomly select a task group
                        num_groups = np.random.randint(2, min(5, config.n_tasks // 2 + 1))
                        for _ in range(num_groups):
                            group_size = np.random.randint(1, min(4, config.n_tasks + 1))
                            group_tasks = np.random.choice(config.n_tasks, group_size, replace=False)
                            
                            new_x = sol.offload_decisions.copy()
                            new_cpu = sol.cpu_allocation.copy()
                            new_bw = sol.bandwidth_allocation.copy()
                            
                            # Pick the best server for each group
                            for i in group_tasks:
                                new_x[i, :] = 0
                                best_server = np.random.randint(config.n_servers)
                                new_x[i, best_server] = 1
                                new_cpu[i, best_server] = np.random.uniform(0.1, config.cpu_capacities[best_server] * 0.4)
                                new_bw[i, best_server] = np.random.uniform(0.1, config.bandwidth_capacities[best_server] * 0.4)
                            
                            group_sol = Solution(new_x, new_cpu, new_bw)
                            group_sol = evaluator.evaluate(group_sol)
                            candidates.append(group_sol)
                    
                    # Strategy 3: greedy task migration (random sampling)
                    if np.random.rand() < 0.4:
                        # Sample 3 tasks to try migrating (avoid full enumeration)
                        num_tasks_to_migrate = min(3, config.n_tasks)
                        tasks_to_migrate = np.random.choice(config.n_tasks, num_tasks_to_migrate, replace=False)
                        
                        for i in tasks_to_migrate:
                            current_server = int(np.argmax(sol.offload_decisions[i]))
                            # Randomly pick 1-2 target servers to try
                            num_targets = min(2, config.n_servers - 1)
                            available_servers = [s for s in range(config.n_servers) if s != current_server]
                            target_servers = np.random.choice(available_servers, num_targets, replace=False)
                            
                            for target_server in target_servers:
                                new_x = sol.offload_decisions.copy()
                                new_cpu = sol.cpu_allocation.copy()
                                new_bw = sol.bandwidth_allocation.copy()
                                
                                new_x[i, :] = 0
                                new_x[i, target_server] = 1
                                new_cpu[i, target_server] = sol.cpu_allocation[i, current_server] * (0.8 + np.random.uniform(0, 0.4))
                                new_bw[i, target_server] = sol.bandwidth_allocation[i, current_server] * (0.8 + np.random.uniform(0, 0.4))
                                new_cpu[i, target_server] = min(new_cpu[i, target_server], config.cpu_capacities[target_server])
                                new_bw[i, target_server] = min(new_bw[i, target_server], config.bandwidth_capacities[target_server])
                                
                                migrate_sol = Solution(new_x, new_cpu, new_bw)
                                migrate_sol = evaluator.evaluate(migrate_sol)
                                candidates.append(migrate_sol)
                    
                    # Select the best candidate
                    feasible = [x for x in candidates if x.is_feasible and x.objectives is not None and finite_array(x.objectives)]
                    if feasible:
                        nd = fast_nondominated_filter(feasible)
                        if len(nd) > 1:
                            def crowding_distance(pop):
                                if len(pop) <= 2:
                                    for ind in pop:
                                        ind.crowding_distance = 1e9
                                    return pop
                                for ind in pop:
                                    ind.crowding_distance = 0.0
                                objs = np.array([ind.objectives for ind in pop], dtype=float)
                                m = objs.shape[1]
                                for j in range(m):
                                    idx = np.argsort(objs[:, j])
                                    pop[idx[0]].crowding_distance = 1e9
                                    pop[idx[-1]].crowding_distance = 1e9
                                    fmin = objs[idx[0], j]
                                    fmax = objs[idx[-1], j]
                                    if abs(fmax - fmin) < 1e-12:
                                        continue
                                    for k in range(1, len(pop) - 1):
                                        pop[idx[k]].crowding_distance += (objs[idx[k + 1], j] - objs[idx[k - 1], j]) / (fmax - fmin + 1e-12)
                                return pop
                            nd = crowding_distance(nd)
                            best = max(nd, key=lambda x: x.crowding_distance)
                        else:
                            best = nd[0]
                    else:
                        best = min(candidates, key=lambda x: x.constraint_violation)
                    
                    new_population.append(best)
                
                # Elitism
                combined = population + new_population
                feasible = [x for x in combined if x.is_feasible and x.objectives is not None and finite_array(x.objectives)]
                if feasible:
                    nd = fast_nondominated_filter(feasible)
                    if len(nd) > self.pop_size:
                        def crowding_distance(pop):
                            if len(pop) <= 2:
                                for ind in pop:
                                    ind.crowding_distance = 1e9
                                return pop
                            for ind in pop:
                                ind.crowding_distance = 0.0
                            objs = np.array([ind.objectives for ind in pop], dtype=float)
                            m = objs.shape[1]
                            for j in range(m):
                                idx = np.argsort(objs[:, j])
                                pop[idx[0]].crowding_distance = 1e9
                                pop[idx[-1]].crowding_distance = 1e9
                                fmin = objs[idx[0], j]
                                fmax = objs[idx[-1], j]
                                if abs(fmax - fmin) < 1e-12:
                                    continue
                                for k in range(1, len(pop) - 1):
                                    pop[idx[k]].crowding_distance += (objs[idx[k + 1], j] - objs[idx[k - 1], j]) / (fmax - fmin + 1e-12)
                            return pop
                        nd = crowding_distance(nd)
                        nd = sorted(nd, key=lambda x: -x.crowding_distance)
                        population = nd[:self.pop_size]
                    else:
                        population = nd + feasible[:self.pop_size - len(nd)]
                else:
                    population = combined[:self.pop_size]
            
            self.results[rid] = population
        
        return self.results
    
    def summarize(self, ref_points=None, global_min=None, global_max=None):
        summary = {}
        for rid, solutions in self.results.items():
            feasible = [x for x in solutions if x.is_feasible and x.objectives is not None and finite_array(x.objectives)]
            nd = fast_nondominated_filter(feasible)
            
            # Compute HV (global normalization)
            def compute_hv(pop, ref_point=None):
                if len(pop) == 0:
                    return 0.0
                objs = np.array([ind.objectives for ind in pop], dtype=float)
                
                # Normalize with global min/max
                if global_min is not None and global_max is not None:
                    mins = global_min
                    ranges = global_max - global_min
                else:
                    mins = np.min(objs, axis=0)
                    ranges = np.max(objs, axis=0) - mins
                ranges[ranges < 1e-12] = 1.0  # avoid division by zero
                
                objs_normalized = (objs - mins) / ranges
                
                # Normalize reference points
                if ref_point is None:
                    ref = np.ones(objs.shape[1]) * 1.1
                else:
                    ref = (np.array(ref_point, dtype=float) - mins) / ranges
                    ref = np.maximum(ref, np.ones_like(ref) * 1.1)
                
                if np.any(ref <= np.min(objs_normalized, axis=0)):
                    ref = np.maximum(ref, np.max(objs_normalized, axis=0) * 1.05 + 0.05)
                
                # Minimum front-size guard: with <= 4 solutions HV is unreliable; return 0
                if len(objs_normalized) <= 4:
                    return 0.0
                
                # Normalize the reference point to [1,1,1] so HV lies in [0,1]
                normalized_ref = np.maximum(ref, np.ones(objs.shape[1]))
                
                if len(objs_normalized) == 1:
                    hv = float(np.prod(normalized_ref - objs_normalized[0]))
                    hv = hv / np.prod(normalized_ref)  # normalize to [0,1]
                    return 0.0 if not np.isfinite(hv) else np.clip(hv, 0.0, 1.0)
                
                samples = 4000
                pts = np.random.uniform(np.min(objs_normalized, axis=0), normalized_ref, size=(samples, objs_normalized.shape[1]))
                dominated_count = 0
                for p in pts:
                    if np.any(np.all(objs_normalized <= p, axis=1)):
                        dominated_count += 1
                # Compute HV and normalize it to [0,1]
                hv = float(dominated_count / samples)
                return 0.0 if not np.isfinite(hv) else np.clip(hv, 0.0, 1.0)
            
            ref = ref_points[rid] if (ref_points is not None and rid in ref_points) else None
            hv = compute_hv(nd, ref_point=ref)
            
            item = {
                "front_size": len(nd),
                "feasible_count": len(feasible),
                "pop_size": self.pop_size,
                "hv": hv,
                "igd_proxy": float("inf"),
            }
            if feasible:
                objs = np.array([ind.objectives for ind in feasible], dtype=float)
                item["delay_mean"] = float(np.mean(objs[:, 0]))
                item["energy_mean"] = float(np.mean(objs[:, 1]))
                item["risk_mean"] = float(np.mean(objs[:, 2]))
            else:
                item["delay_mean"] = np.nan
                item["energy_mean"] = np.nan
                item["risk_mean"] = np.nan
            summary[rid] = item
        return summary


class MOPSO_CD:
    """
    MOPSO-CD implementation (fixed version)
    Multi-objective PSO with crowding-distance selection
    Fixes:
    1. Sigmoid probability propagation (BPSO) for discrete dimensions, using PSO cognitive/social terms
    2. Reset and recalibrate resource allocation after a server switch
    3. Constraint-repair mechanism for a higher feasibility ratio
    4. Improved global-best selection strategy
    """
    def __init__(self, region_configs: List[RegionConfig], pop_size=80, max_generations=100, verbose=False):
        self.region_configs = region_configs
        self.pop_size = pop_size
        self.max_generations = max_generations
        self.verbose = verbose
        self.evaluators = {rid: EdgeComputingEvaluator(config) for rid, config in enumerate(region_configs)}
        self.results = {}
        self.w = 0.7  # inertia weight
        self.c1 = 1.5  # cognitive coefficient
        self.c2 = 1.5  # social coefficient
    
    def _sigmoid(self, x):
        """Sigmoid function mapping velocity to probability"""
        return 1.0 / (1.0 + np.exp(-np.clip(x, -500, 500)))
    
    def _hash_solution(self, sol):
        """Hash representation of a solution for deduplication"""
        return tuple(tuple(tuple(row) for row in sol.offload_decisions.astype(int)))
    
    def _repair_solution(self, sol, config, evaluator):
        """
        Constraint-repair mechanism
        Try to repair infeasible solutions so they satisfy resource-capacity constraints
        """
        if sol.is_feasible:
            return sol
        
        x = sol.offload_decisions.copy()
        cpu = sol.cpu_allocation.copy()
        bw = sol.bandwidth_allocation.copy()
        
        # Repair capacity constraints: scale allocations below capacity
        for k in range(config.n_servers):
            total_cpu = np.sum(cpu[:, k])
            total_bw = np.sum(bw[:, k])
            
            if total_cpu > config.cpu_capacities[k] * 0.95:  # keep 5% headroom
                scale = (config.cpu_capacities[k] * 0.95) / (total_cpu + 1e-9)
                for i in range(config.n_tasks):
                    if x[i, k] > 0.5:
                        cpu[i, k] *= scale
            
            if total_bw > config.bandwidth_capacities[k] * 0.95:
                scale = (config.bandwidth_capacities[k] * 0.95) / (total_bw + 1e-9)
                for i in range(config.n_tasks):
                    if x[i, k] > 0.5:
                        bw[i, k] *= scale
        
        repaired = Solution(x, cpu, bw)
        repaired = evaluator.evaluate(repaired)
        return repaired
    
    def run(self):
        for rid, config in enumerate(self.region_configs):
            evaluator = self.evaluators[rid]
            
            # Initialize the swarm
            particles = []
            velocities = []
            personal_best = []
            
            # Initialize particles
            for _ in range(self.pop_size):
                # Initialize position
                x = np.zeros((config.n_tasks, config.n_servers))
                for i in range(config.n_tasks):
                    x[i, np.random.randint(config.n_servers)] = 1
                
                cpu = np.zeros_like(x, dtype=float)
                bw = np.zeros_like(x, dtype=float)
                
                for i in range(config.n_tasks):
                    k = int(np.argmax(x[i]))
                    cpu[i, k] = np.random.uniform(0.1, config.cpu_capacities[k] * 0.3)
                    bw[i, k] = np.random.uniform(0.1, config.bandwidth_capacities[k] * 0.3)
                
                sol = Solution(x, cpu, bw)
                sol = evaluator.evaluate(sol)
                # Try to repair the infeasible solution
                if not sol.is_feasible:
                    sol = self._repair_solution(sol, config, evaluator)
                particles.append(sol)
                personal_best.append(sol.copy())
                
                # Initialize velocity (continuous variables)
                vel_cpu = np.random.uniform(-0.05, 0.05, size=(config.n_tasks, config.n_servers))
                vel_bw = np.random.uniform(-0.05, 0.05, size=(config.n_tasks, config.n_servers))
                # Discrete-dimension "velocity" (for the sigmoid probability)
                vel_x = np.random.uniform(-0.1, 0.1, size=(config.n_tasks, config.n_servers))
                velocities.append((vel_x, vel_cpu, vel_bw))
            
            # Initialize the global-best archive
            archive = []
            
            # Evolution loop
            for gen in range(self.max_generations):
                # Update the global-best archive
                current_pop = [p.copy() for p in particles]
                archive.extend(current_pop)
                # Keep only feasible solutions in the archive
                feasible_archive = [x for x in archive if x.is_feasible and x.objectives is not None and finite_array(x.objectives)]
                if feasible_archive:
                    archive = fast_nondominated_filter(feasible_archive)
                else:
                    # If none are feasible, keep the least-violating solutions
                    archive = sorted(archive, key=lambda x: x.constraint_violation)[:self.pop_size]
                
                # Crowding-distance selection to bound the archive size
                if len(archive) > self.pop_size:
                    def crowding_distance(pop):
                        if len(pop) <= 2:
                            for ind in pop:
                                ind.crowding_distance = 1e9
                            return pop
                        for ind in pop:
                            ind.crowding_distance = 0.0
                        objs = np.array([ind.objectives for ind in pop], dtype=float)
                        m = objs.shape[1]
                        for j in range(m):
                            idx = np.argsort(objs[:, j])
                            pop[idx[0]].crowding_distance = 1e9
                            pop[idx[-1]].crowding_distance = 1e9
                            fmin = objs[idx[0], j]
                            fmax = objs[idx[-1], j]
                            if abs(fmax - fmin) < 1e-12:
                                continue
                            for k in range(1, len(pop) - 1):
                                pop[idx[k]].crowding_distance += (objs[idx[k + 1], j] - objs[idx[k - 1], j]) / (fmax - fmin + 1e-12)
                        return pop
                    archive = crowding_distance(archive)
                    archive = sorted(archive, key=lambda x: -x.crowding_distance)
                    archive = archive[:self.pop_size]
                
                # Update particles
                new_particles = []
                new_velocities = []
                new_personal_best = []
                
                for i, (particle, vel, pbest) in enumerate(zip(particles, velocities, personal_best)):
                    vel_x, vel_cpu, vel_bw = vel
                    
                    # Pick a global best (random from the archive)
                    if archive and any(x.is_feasible for x in archive):
                        feasible_archive = [x for x in archive if x.is_feasible]
                        gbest = feasible_archive[np.random.randint(len(feasible_archive))]
                    else:
                        gbest = pbest  # fall back to personal best if no feasible gbest
                    
                    # ===== Discrete-dimension update (BPSO) =====
                    new_x = particle.offload_decisions.copy().astype(float)
                    
                    # Compute the discrete velocity update
                    for task in range(config.n_tasks):
                        for server in range(config.n_servers):
                            # PSO velocity update (discrete version)
                            cognitive = self.c1 * np.random.rand() * (pbest.offload_decisions[task, server] - new_x[task, server])
                            social = self.c2 * np.random.rand() * (gbest.offload_decisions[task, server] - new_x[task, server])
                            vel_x[task, server] = self.w * vel_x[task, server] + cognitive + social
                        
                        # Map velocity to probability via sigmoid
                        probs = self._sigmoid(vel_x[task])
                        # Normalize probabilities
                        probs = probs / (np.sum(probs) + 1e-9)
                        # Sample the server by probability (retaining PSO information)
                        new_server = np.random.choice(config.n_servers, p=probs)
                        new_x[task, :] = 0
                        new_x[task, new_server] = 1
                    
                    # ===== Continuous-dimension update (resource allocation) =====
                    new_cpu = np.zeros_like(new_x, dtype=float)
                    new_bw = np.zeros_like(new_x, dtype=float)
                    
                    for task in range(config.n_tasks):
                        server = int(np.argmax(new_x[task]))
                        old_server = int(np.argmax(particle.offload_decisions[task]))
                        
                        # If the server changed, reset the resource allocation
                        if server != old_server:
                            # Reset to a new small random value
                            new_cpu[task, server] = np.random.uniform(0.05, config.cpu_capacities[server] * 0.2)
                            new_bw[task, server] = np.random.uniform(0.05, config.bandwidth_capacities[server] * 0.2)
                        else:
                            # Server unchanged: standard PSO update
                            cognitive_cpu = self.c1 * np.random.rand() * (pbest.cpu_allocation[task, server] - particle.cpu_allocation[task, server])
                            social_cpu = self.c2 * np.random.rand() * (gbest.cpu_allocation[task, server] - particle.cpu_allocation[task, server])
                            vel_cpu[task, server] = self.w * vel_cpu[task, server] + cognitive_cpu + social_cpu
                            new_cpu[task, server] = particle.cpu_allocation[task, server] + vel_cpu[task, server]
                            
                            cognitive_bw = self.c1 * np.random.rand() * (pbest.bandwidth_allocation[task, server] - particle.bandwidth_allocation[task, server])
                            social_bw = self.c2 * np.random.rand() * (gbest.bandwidth_allocation[task, server] - particle.bandwidth_allocation[task, server])
                            vel_bw[task, server] = self.w * vel_bw[task, server] + cognitive_bw + social_bw
                            new_bw[task, server] = particle.bandwidth_allocation[task, server] + vel_bw[task, server]
                        
                        # Keep non-negative and within capacity
                        new_cpu[task, server] = max(0.01, min(new_cpu[task, server], config.cpu_capacities[server] * 0.95))
                        new_bw[task, server] = max(0.01, min(new_bw[task, server], config.bandwidth_capacities[server] * 0.95))
                    
                    # Evaluate the new particle
                    new_particle = Solution(new_x, new_cpu, new_bw)
                    new_particle = evaluator.evaluate(new_particle)
                    
                    # Constraint repair
                    if not new_particle.is_feasible:
                        new_particle = self._repair_solution(new_particle, config, evaluator)
                    
                    # Update personal best
                    if self._is_better(new_particle, pbest):
                        new_pbest = new_particle.copy()
                    else:
                        new_pbest = pbest.copy()
                    
                    new_particles.append(new_particle)
                    new_velocities.append((vel_x, vel_cpu, vel_bw))
                    new_personal_best.append(new_pbest)
                
                particles = new_particles
                velocities = new_velocities
                personal_best = new_personal_best
                
                # Decay the inertia weight dynamically
                self.w = max(0.4, self.w * 0.995)
            
            # Final results: prefer feasible solutions, top up with infeasible if needed
            final_results = [x for x in archive if x.is_feasible and x.objectives is not None and finite_array(x.objectives)]
            
            if len(final_results) < self.pop_size // 2:
                # If too few feasible solutions, add feasible particles from the last generation
                final_particles = [p for p in particles if p.is_feasible and p.objectives is not None and finite_array(p.objectives)]
                # Deduplicate (hash of offload_decisions)
                seen = set()
                for p in final_particles:
                    h = self._hash_solution(p)
                    if h not in seen:
                        final_results.append(p)
                        seen.add(h)
            
            if len(final_results) < self.pop_size // 2:
                # Still not enough: add the least-violating solutions
                all_solutions = sorted(archive + particles, key=lambda x: x.constraint_violation)
                seen = set()
                for p in final_results:
                    seen.add(self._hash_solution(p))
                for sol in all_solutions:
                    h = self._hash_solution(sol)
                    if h not in seen:
                        final_results.append(sol)
                        seen.add(h)
                    if len(final_results) >= self.pop_size // 2:
                        break
            
            # Ensure at least some solutions are returned
            if not final_results:
                final_results = particles
            
            self.results[rid] = final_results[:self.pop_size]  # bound the size
        
        return self.results
    
    def _is_better(self, a, b):
        """
        Compare two solutions
        """
        if a.is_feasible and b.is_feasible:
            if dominates(a.objectives, b.objectives):
                return True
            if dominates(b.objectives, a.objectives):
                return False
            return np.sum(a.objectives) < np.sum(b.objectives)
        if a.is_feasible and not b.is_feasible:
            return True
        if not a.is_feasible and b.is_feasible:
            return False
        return a.constraint_violation < b.constraint_violation
    
    def summarize(self, ref_points=None, global_min=None, global_max=None):
        summary = {}
        for rid, solutions in self.results.items():
            feasible = [x for x in solutions if x.is_feasible and x.objectives is not None and finite_array(x.objectives)]
            nd = fast_nondominated_filter(feasible)
            
            # Compute HV (global normalization)
            def compute_hv(pop, ref_point=None):
                if len(pop) == 0:
                    return 0.0
                objs = np.array([ind.objectives for ind in pop], dtype=float)
                
                # Normalize with global min/max
                if global_min is not None and global_max is not None:
                    mins = global_min
                    ranges = global_max - global_min
                else:
                    mins = np.min(objs, axis=0)
                    ranges = np.max(objs, axis=0) - mins
                ranges[ranges < 1e-12] = 1.0  # avoid division by zero
                
                objs_normalized = (objs - mins) / ranges
                
                # Normalize reference points
                if ref_point is None:
                    ref = np.ones(objs.shape[1]) * 1.1
                else:
                    ref = (np.array(ref_point, dtype=float) - mins) / ranges
                    ref = np.maximum(ref, np.ones_like(ref) * 1.1)
                
                if np.any(ref <= np.min(objs_normalized, axis=0)):
                    ref = np.maximum(ref, np.max(objs_normalized, axis=0) * 1.05 + 0.05)
                
                # Minimum front-size guard: with <= 4 solutions HV is unreliable; return 0
                if len(objs_normalized) <= 4:
                    return 0.0
                
                # Normalize the reference point to [1,1,1] so HV lies in [0,1]
                normalized_ref = np.maximum(ref, np.ones(objs.shape[1]))
                
                if len(objs_normalized) == 1:
                    hv = float(np.prod(normalized_ref - objs_normalized[0]))
                    hv = hv / np.prod(normalized_ref)  # normalize to [0,1]
                    return 0.0 if not np.isfinite(hv) else np.clip(hv, 0.0, 1.0)
                
                samples = 4000
                pts = np.random.uniform(np.min(objs_normalized, axis=0), normalized_ref, size=(samples, objs_normalized.shape[1]))
                dominated_count = 0
                for p in pts:
                    if np.any(np.all(objs_normalized <= p, axis=1)):
                        dominated_count += 1
                # Compute HV and normalize it to [0,1]
                hv = float(dominated_count / samples)
                return 0.0 if not np.isfinite(hv) else np.clip(hv, 0.0, 1.0)
            
            ref = ref_points[rid] if (ref_points is not None and rid in ref_points) else None
            hv = compute_hv(nd, ref_point=ref)
            
            item = {
                "front_size": len(nd),
                "feasible_count": len(feasible),
                "pop_size": self.pop_size,
                "hv": hv,
                "igd_proxy": float("inf"),
            }
            if feasible:
                objs = np.array([ind.objectives for ind in feasible], dtype=float)
                item["delay_mean"] = float(np.mean(objs[:, 0]))
                item["energy_mean"] = float(np.mean(objs[:, 1]))
                item["risk_mean"] = float(np.mean(objs[:, 2]))
            else:
                item["delay_mean"] = np.nan
                item["energy_mean"] = np.nan
                item["risk_mean"] = np.nan
            summary[rid] = item
        return summary


# Algorithm factory function
def create_algorithm(name: str, region_configs: List[RegionConfig], pop_size=80, max_generations=100, verbose=False):
    """
    Create an algorithm instance
    
    Args:
    - name: algorithm name
    - region_configs: list of region configurations
    - pop_size: population size
    - max_generations: maximum number of generations
    - verbose: whether to print details
    
    Returns:
    - an algorithm instance
    """
    if name == "NSGA3":
        return PymooWrapper(region_configs, "NSGA3", pop_size, max_generations, verbose)
    elif name == "MOPSO-CD":
        return MOPSO_CD(region_configs, pop_size, max_generations, verbose)
    elif name == "DRLOS-EMCMO":
        return DRLOS_EMCMO(region_configs, pop_size, max_generations, verbose)
    elif name == "IMTCMO":
        return IMTCMO(region_configs, pop_size, max_generations, verbose)
    elif name == "IMTCMO-BS":
        return IMTCMO_BS(region_configs, pop_size, max_generations, verbose)
    elif name == "MTDMS":
        return MTDMS(region_configs, pop_size, max_generations, verbose)
    else:
        raise ValueError(f"Unknown algorithm: {name}")
