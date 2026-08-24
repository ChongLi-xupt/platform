# -*- coding: utf-8 -*-
"""
my_pfdm_cmoea3.py

PFDM-CMOEA Complete Upgraded Edition
A dual-membrane constrained multi-objective evolutionary algorithm (enhanced edition)
for joint task offloading and resource allocation in heterogeneous edge computing environments.

Core enhancements:
1. Preserves the overall PFDM-CMOEA design: cross-region elite transfer + dual membrane
   + hierarchical constraints + hybrid encoding
2. Incorporates ideas from C-TAEA:
   - Synergistic FM / EM reinforcement
   - Near-feasible boundary solutions retained by pattern and direction
   - Dual membranes participate in mating / selection
3. Incorporates ideas from RVEA:
   - Reference vectors
   - Objective normalization
   - APD (angle-penalized distance) guides feasible-solution selection
4. Unified HV reference points for fair comparison across baselines
5. Additional baselines
6. Additional complex scenarios

Terminology calibration note (P0-4):
  In this codebase the terms "federation/federated/personalized federation" refer to
  the Similarity-Gated Elite Transfer (SG-ET) mechanism, a variant of the island model,
  rather than Federated Learning (FL) in the strict sense. The mechanism involves no
  model-parameter aggregation, no gradient computation, and no nested structure of
  local multi-step training x global rounds. The "federation" naming is kept only for
  backward compatibility; the authoritative semantics follow this note and the PersonalizedFederationHub documentation.
"""

import time
import math
import random
import warnings
from dataclasses import dataclass
from typing import List, Dict, Tuple, Optional, Any

import numpy as np

warnings.filterwarnings("ignore")

# ============================================================
# 1. Utils
# ============================================================

def set_seed(seed: int = 42):
    random.seed(seed)
    np.random.seed(seed)

def safe_div(a: float, b: float, eps: float = 1e-12) -> float:
    return a / max(abs(b), eps)

def dominates(a: np.ndarray, b: np.ndarray) -> bool:
    return np.all(a <= b) and np.any(a < b)

def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    na = np.linalg.norm(a)
    nb = np.linalg.norm(b)
    if na < 1e-12 or nb < 1e-12:
        return 0.0
    return float(np.dot(a, b) / (na * nb))

def finite_array(arr: np.ndarray) -> bool:
    return arr is not None and np.all(np.isfinite(arr))

def euclidean(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.linalg.norm(a - b))

def solution_signature(sol: "Solution", round_digits: int = 6) -> Tuple:
    if sol is None:
        return ("none",)

    try:
        if sol.offload_decisions is None:
            offload_pos = ("no_offload",)
        else:
            offload_pos = tuple(np.argmax(sol.offload_decisions, axis=1).tolist())
    except Exception:
        offload_pos = ("bad_offload",)

    try:
        if sol.cpu_allocation is None:
            cpu_sum = ("no_cpu",)
        else:
            arr = np.sum(sol.cpu_allocation, axis=1)
            arr = np.where(np.isfinite(arr), arr, 0.0)
            cpu_sum = tuple(np.round(arr, round_digits).tolist())
    except Exception:
        cpu_sum = ("bad_cpu",)

    try:
        if sol.bandwidth_allocation is None:
            bw_sum = ("no_bw",)
        else:
            arr = np.sum(sol.bandwidth_allocation, axis=1)
            arr = np.where(np.isfinite(arr), arr, 0.0)
            bw_sum = tuple(np.round(arr, round_digits).tolist())
    except Exception:
        bw_sum = ("bad_bw",)

    try:
        if sol.objectives is None:
            obj = ("no_obj",)
        else:
            arr = np.where(np.isfinite(sol.objectives), sol.objectives, 0.0)
            obj = tuple(np.round(arr, round_digits).tolist())
    except Exception:
        obj = ("bad_obj",)
    
    cv = round(float(sol.constraint_violation), round_digits) if sol.constraint_violation is not None and np.isfinite(sol.constraint_violation) else -1
    feasible = bool(sol.is_feasible) if sol.is_feasible is not None else False
    return (offload_pos, cpu_sum, bw_sum, obj, cv, feasible)

def unique_solutions(solutions: List["Solution"]) -> List["Solution"]:
    seen = set()
    out = []
    for s in solutions:
        if s is None:
            continue
        sig = solution_signature(s)
        if sig not in seen:
            seen.add(sig)
            out.append(s)
    return out

def ensure_nonempty(lst: List[Any], fallback: List[Any], target_size: int) -> List[Any]:
    if len(lst) >= target_size:
        return lst[:target_size]
    out = lst[:]
    if len(fallback) == 0:
        return out[:target_size]
    while len(out) < target_size:
        out.append(fallback[np.random.randint(len(fallback))])
    return out[:target_size]

def normalize_objectives(objs: np.ndarray, ideal: Optional[np.ndarray] = None, nadir: Optional[np.ndarray] = None):
    if len(objs) == 0:
        return objs, np.zeros(0), np.ones(0)
    if ideal is None:
        ideal = np.min(objs, axis=0)
    if nadir is None:
        nadir = np.max(objs, axis=0)
    norm = (objs - ideal) / (nadir - ideal + 1e-12)
    return norm, ideal, nadir

def constraint_pattern(sol: "Solution", evaluator: "EdgeComputingEvaluator") -> Tuple[int, int, int, int, int]:
    """
    Constraint pattern signature:
    1. assignment (C1)
    2. cpu (C2)
    3. bandwidth (C3)
    4. deadline (C4)
    5. critical_security (Scheme A: security violation of the critical task subset only)
    """
    if sol.constraints is None:
        return (1, 1, 1, 1, 1)

    cfg = evaluator.cfg
    nt, ns = cfg.n_tasks, cfg.n_servers
    v = sol.constraints
    idx = 0
    c1 = np.sum(v[idx:idx + nt]); idx += nt
    c2 = np.sum(v[idx:idx + ns]); idx += ns
    c3 = np.sum(v[idx:idx + ns]); idx += ns
    c4 = np.sum(v[idx:idx + nt]); idx += nt
    # C5 removed: the constraint vector no longer contains a security term
    # Critical-task security violation is read from sol.critical_sec_violation

    return (
        int(c1 > 1e-10),
        int(c2 > 1e-10),
        int(c3 > 1e-10),
        int(c4 > 1e-10),
        int(sol.critical_sec_violation > 1e-10),
    )

# ============================================================
# 2. Data Structures
# ============================================================

@dataclass
class RegionConfig:
    region_id: int
    n_tasks: int
    n_servers: int
    n_objectives: int = 3

    cpu_capacities: np.ndarray = None
    bandwidth_capacities: np.ndarray = None
    task_cpu_demands: np.ndarray = None
    task_data_sizes: np.ndarray = None
    task_deadlines: np.ndarray = None
    task_priorities: np.ndarray = None
    task_security_levels: np.ndarray = None
    server_security_levels: np.ndarray = None
    propagation_delays: np.ndarray = None

    energy_coeff_compute: float = 1e-6
    energy_coeff_transmit: float = 1e-4

    # Scheme A: security-constraint softening parameters
    # critical_security_threshold: tasks with security level >= this value form the critical subset C
    # For tasks in C, violations enter the hierarchical violation vector (soft constraint); for non-C tasks, they only affect the f3 objective
    critical_security_threshold: int = 4

    def __post_init__(self):
        ns, nt = self.n_servers, self.n_tasks
        if self.cpu_capacities is None:
            self.cpu_capacities = np.random.uniform(5, 20, ns)
        if self.bandwidth_capacities is None:
            self.bandwidth_capacities = np.random.uniform(10, 50, ns)
        if self.task_cpu_demands is None:
            self.task_cpu_demands = np.random.uniform(0.5, 3.0, nt)
        if self.task_data_sizes is None:
            self.task_data_sizes = np.random.uniform(0.1, 2.0, nt)
        if self.task_deadlines is None:
            self.task_deadlines = np.random.uniform(1.0, 10.0, nt)
        if self.task_priorities is None:
            self.task_priorities = np.random.uniform(0.5, 2.0, nt)
        if self.task_security_levels is None:
            self.task_security_levels = np.random.randint(1, 4, nt)
        if self.server_security_levels is None:
            self.server_security_levels = np.random.randint(1, 5, ns)
        if self.propagation_delays is None:
            self.propagation_delays = np.random.uniform(0.01, 0.1, ns)

    @property
    def critical_task_indices(self) -> np.ndarray:
        """Return indices of the critical task subset C (security level >= critical_security_threshold)"""
        return np.where(self.task_security_levels >= self.critical_security_threshold)[0]

@dataclass(eq=False)
class Solution:
    offload_decisions: np.ndarray
    cpu_allocation: np.ndarray
    bandwidth_allocation: np.ndarray

    objectives: Optional[np.ndarray] = None
    constraints: Optional[np.ndarray] = None
    constraint_violation: float = 0.0
    is_feasible: bool = False

    # Scheme A: critical-task security violation (soft, counted for i in C only; used for hierarchical comparison)
    critical_sec_violation: float = 0.0

    membrane_tag: str = ""
    crowding_distance: float = 0.0
    niche_score: float = 0.0
    ref_idx: int = -1
    angle_to_ref: float = 0.0
    apd_score: float = 1e18

    def copy(self):
        return Solution(
            offload_decisions=self.offload_decisions.copy(),
            cpu_allocation=self.cpu_allocation.copy(),
            bandwidth_allocation=self.bandwidth_allocation.copy(),
            objectives=None if self.objectives is None else self.objectives.copy(),
            constraints=None if self.constraints is None else self.constraints.copy(),
            constraint_violation=float(self.constraint_violation),
            is_feasible=bool(self.is_feasible),
            critical_sec_violation=float(self.critical_sec_violation),
            membrane_tag=self.membrane_tag,
            crowding_distance=float(self.crowding_distance),
            niche_score=float(self.niche_score),
            ref_idx=int(self.ref_idx),
            angle_to_ref=float(self.angle_to_ref),
            apd_score=float(self.apd_score),
        )

@dataclass
class KnowledgeSummary:
    region_id: int
    obj_mean: np.ndarray
    obj_std: np.ndarray
    feasible_ratio: float
    avg_cv: float
    resource_pressure: np.ndarray
    task_profile: np.ndarray
    niche_occupancy: np.ndarray
    generation: int

# ============================================================
# 3. Reference Vector Manager (RVEA-style)
# ============================================================

class ReferenceVectorManager:
    def __init__(self, n_obj: int = 3, divisions: int = 6):
        self.n_obj = n_obj
        self.divisions = divisions
        self.vectors = self._generate_simplex_vectors(n_obj, divisions)
        self.vectors = self._normalize_rows(self.vectors)
        self.theta_bar = self._compute_characteristic_angle()

    def _generate_simplex_vectors(self, m: int, H: int) -> np.ndarray:
        if m == 3:
            vecs = []
            for i in range(H + 1):
                for j in range(H + 1 - i):
                    k = H - i - j
                    vecs.append([i / H, j / H, k / H])
            return np.array(vecs, dtype=float)
        # fallback random
        raw = np.random.rand(max(20, H * m), m)
        raw = raw / (np.sum(raw, axis=1, keepdims=True) + 1e-12)
        return raw

    def _normalize_rows(self, arr: np.ndarray) -> np.ndarray:
        norms = np.linalg.norm(arr, axis=1, keepdims=True) + 1e-12
        return arr / norms

    def _compute_characteristic_angle(self) -> float:
        if len(self.vectors) < 2:
            return math.pi
        pairwise_cosine = self.vectors @ self.vectors.T
        tril = np.tril(pairwise_cosine, k=-1)
        min_cosine = np.min(tril[tril > 0]) if np.any(tril > 0) else -1.0
        min_cosine = np.clip(min_cosine, -1.0, 1.0)
        return float(math.acos(min_cosine))

    def normalize_objs(self, objs: np.ndarray, ideal=None, nadir=None):
        return normalize_objectives(objs, ideal, nadir)

    def associate(self, norm_objs: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """
        Returns the reference-vector index and angle associated with each solution
        """
        if len(norm_objs) == 0:
            return np.array([], dtype=int), np.array([], dtype=float)

        X = norm_objs.copy()
        xnorm = np.linalg.norm(X, axis=1, keepdims=True) + 1e-12
        Xn = X / xnorm

        cosine = np.clip(Xn @ self.vectors.T, -1.0, 1.0)
        idx = np.argmax(cosine, axis=1)
        angles = np.arccos(np.clip(cosine[np.arange(len(X)), idx], -1.0, 1.0))
        return idx.astype(int), angles.astype(float)

    def apd(self, norm_obj: np.ndarray, ref_idx: int, angle: float, generation: int, max_generations: int,
            alpha: float = 2.0, gamma: float = 2.0) -> float:
        progress = generation / max(1, max_generations)
        radial = np.linalg.norm(norm_obj)
        penalty = 1.0 + alpha * (progress ** gamma) * (angle / (self.theta_bar + 1e-12))
        return float(radial * penalty)

# ============================================================
# 4. Evaluator
# ============================================================

class EdgeComputingEvaluator:
    """
    f1: total weighted delay
    f2: total energy consumption
    f3: total security risk
    """

    def __init__(self, config: RegionConfig):
        self.cfg = config

    def evaluate(self, sol: Solution) -> Solution:
        cfg = self.cfg
        x = sol.offload_decisions
        f = sol.cpu_allocation
        b = sol.bandwidth_allocation

        nt, ns = cfg.n_tasks, cfg.n_servers

        total_delay = 0.0
        total_energy = 0.0
        total_risk = 0.0
        task_delays = np.zeros(nt, dtype=float)

        # Scheme A: critical task subset C
        critical_set = set(cfg.critical_task_indices.tolist())

        for i in range(nt):
            assigned = np.where(x[i] > 0.5)[0]
            if len(assigned) == 1:
                k = int(assigned[0])
                comp_delay = cfg.task_cpu_demands[i] / max(f[i, k], 1e-8)
                trans_delay = cfg.task_data_sizes[i] / max(b[i, k], 1e-8) + cfg.propagation_delays[k]
                td = comp_delay + trans_delay
                task_delays[i] = td

                total_delay += cfg.task_priorities[i] * td
                # P1-1: energy-model correction P ~ f^2 -> standard DVFS P ~ f^3
                total_energy += (
                    cfg.energy_coeff_compute * (f[i, k] ** 3) * cfg.task_cpu_demands[i]
                    + cfg.energy_coeff_transmit * cfg.task_data_sizes[i] * b[i, k]
                )
                risk = max(0.0, cfg.task_security_levels[i] - cfg.server_security_levels[k])
                total_risk += risk * cfg.task_priorities[i]
            else:
                task_delays[i] = 1e4

        sol.objectives = np.array([total_delay, total_energy, total_risk], dtype=float)

        violations = []

        # C1: unique-assignment constraint
        for i in range(nt):
            violations.append(abs(float(np.sum(x[i])) - 1.0))

        # C2: CPU capacity constraint
        for k in range(ns):
            cpu_used = 0.0
            for i in range(nt):
                if x[i, k] > 0.5:
                    cpu_used += f[i, k]
            violations.append(max(0.0, cpu_used - cfg.cpu_capacities[k]))

        # C3: bandwidth capacity constraint
        for k in range(ns):
            bw_used = 0.0
            for i in range(nt):
                if x[i, k] > 0.5:
                    bw_used += b[i, k]
            violations.append(max(0.0, bw_used - cfg.bandwidth_capacities[k]))

        # C4: deadline constraint
        for i in range(nt):
            violations.append(max(0.0, task_delays[i] - cfg.task_deadlines[i]))

        # Scheme A: global hard security constraint C5 removed
        # C5 (security) is removed -- security risk now acts only as the f3 objective
        # (soft). For the critical subset C, security violations enter the hierarchical
        # violation vector (via critical_sec_violation) for infeasible-solution comparison.

        sol.constraints = np.array(violations, dtype=float)
        sol.constraint_violation = float(np.sum(sol.constraints))
        sol.is_feasible = sol.constraint_violation <= 1e-8

        # Compute the critical-task security violation (i in C only) for hierarchical comparison
        critical_sec_viol = 0.0
        for i in critical_set:
            assigned = np.where(x[i] > 0.5)[0]
            if len(assigned) == 1:
                k = int(assigned[0])
                critical_sec_viol += max(0.0, cfg.task_security_levels[i] - cfg.server_security_levels[k])
            else:
                critical_sec_viol += 1.0
        sol.critical_sec_violation = critical_sec_viol

        return sol

    def batch_evaluate(self, pop: List[Solution]) -> List[Solution]:
        return [self.evaluate(ind) for ind in pop]

    def hierarchical_violation(self, sol: Solution) -> Tuple[float, float, float]:
        cfg = self.cfg
        nt, ns = cfg.n_tasks, cfg.n_servers

        if sol.constraints is None:
            return 1e18, 1e18, 1e18

        v = sol.constraints
        idx = 0
        c1 = np.sum(v[idx:idx + nt]); idx += nt  # C1: assignment
        c2 = np.sum(v[idx:idx + ns]); idx += ns  # C2: cpu
        c3 = np.sum(v[idx:idx + ns]); idx += ns  # C3: bandwidth
        c4 = np.sum(v[idx:idx + nt]); idx += nt  # C4: deadline
        # C5 removed: no security term is read from the constraint vector

        # Scheme A: layer1 = assignment violations + critical-task security violations (i in C only)
        layer1 = float(c1 + sol.critical_sec_violation)
        layer2 = float(c2 + c3)
        layer3 = float(c4)
        return layer1, layer2, layer3

# ============================================================
# 5. Repair Operator
# ============================================================

class FastRepairOperator:
    def __init__(self, evaluator: EdgeComputingEvaluator):
        self.evaluator = evaluator
        self.cfg = evaluator.cfg

    def repair(self, sol: Solution) -> Solution:
        cfg = self.cfg
        x = sol.offload_decisions.copy()
        f = sol.cpu_allocation.copy()
        b = sol.bandwidth_allocation.copy()

        # 0) dimension-compatibility check
        if x.shape != (cfg.n_tasks, cfg.n_servers):
            x = np.zeros((cfg.n_tasks, cfg.n_servers))
            f = np.zeros((cfg.n_tasks, cfg.n_servers))
            b = np.zeros((cfg.n_tasks, cfg.n_servers))

        # 1) assignment fix
        for i in range(cfg.n_tasks):
            chosen = np.where(x[i] > 0.5)[0]
            if len(chosen) != 1:
                x[i, :] = 0
                scores = []
                for k in range(cfg.n_servers):
                    sec_penalty = max(0.0, cfg.task_security_levels[i] - cfg.server_security_levels[k]) * 100.0
                    score = cfg.propagation_delays[k] + sec_penalty
                    scores.append(score)
                best_k = int(np.argmin(scores))
                x[i, best_k] = 1

        # 2) zero out
        for i in range(cfg.n_tasks):
            for k in range(cfg.n_servers):
                if x[i, k] < 0.5:
                    f[i, k] = 0.0
                    b[i, k] = 0.0

        # 3) positive init
        for i in range(cfg.n_tasks):
            k = int(np.argmax(x[i]))
            if f[i, k] <= 0:
                f[i, k] = min(cfg.cpu_capacities[k] * 0.2, max(0.1, cfg.task_cpu_demands[i]))
            if b[i, k] <= 0:
                b[i, k] = min(cfg.bandwidth_capacities[k] * 0.2, max(0.1, cfg.task_data_sizes[i]))

        # 4) CPU projection
        for k in range(cfg.n_servers):
            idx = [i for i in range(cfg.n_tasks) if x[i, k] > 0.5]
            if not idx:
                continue
            total_cpu = sum(f[i, k] for i in idx)
            if total_cpu > cfg.cpu_capacities[k]:
                scale = 0.95 * cfg.cpu_capacities[k] / (total_cpu + 1e-12)
                for i in idx:
                    f[i, k] = max(0.05, f[i, k] * scale)

        # 5) BW projection
        for k in range(cfg.n_servers):
            idx = [i for i in range(cfg.n_tasks) if x[i, k] > 0.5]
            if not idx:
                continue
            total_bw = sum(b[i, k] for i in idx)
            if total_bw > cfg.bandwidth_capacities[k]:
                scale = 0.95 * cfg.bandwidth_capacities[k] / (total_bw + 1e-12)
                for i in idx:
                    b[i, k] = max(0.05, b[i, k] * scale)

        # 6) security-oriented reassignment (Scheme A: enforced for the critical subset C only)
        critical_set = set(cfg.critical_task_indices.tolist())
        for i in range(cfg.n_tasks):
            if i not in critical_set:
                continue  # non-critical task: violation affects f3 only; no forced reassignment
            k = int(np.argmax(x[i]))
            if cfg.task_security_levels[i] > cfg.server_security_levels[k]:
                candidates = [s for s in range(cfg.n_servers) if cfg.server_security_levels[s] >= cfg.task_security_levels[i]]
                if candidates:
                    best_s = min(candidates, key=lambda s: cfg.propagation_delays[s] + 0.1 / max(cfg.cpu_capacities[s], 1e-9))
                    x[i, :] = 0
                    x[i, best_s] = 1
                    f[i, :] = 0.0
                    b[i, :] = 0.0
                    f[i, best_s] = min(cfg.cpu_capacities[best_s] * 0.25, max(0.1, cfg.task_cpu_demands[i]))
                    b[i, best_s] = min(cfg.bandwidth_capacities[best_s] * 0.25, max(0.1, cfg.task_data_sizes[i]))

        # 7) deadline-aware reallocation / reassignment (deterministic mapping, randomness removed)
        tmp = Solution(x, f, b)
        tmp = self.evaluator.evaluate(tmp)
        nt, ns = cfg.n_tasks, cfg.n_servers
        deadline_start = nt + ns + ns

        for i in range(nt):
            if tmp.constraints[deadline_start + i] > 1e-10:
                k = int(np.argmax(x[i]))

                # First top up resources on the current node
                f[i, k] = min(cfg.cpu_capacities[k], f[i, k] * 1.20 + 0.05)
                b[i, k] = min(cfg.bandwidth_capacities[k], b[i, k] * 1.20 + 0.05)

                # Then try migrating to a lower-delay, security-acceptable node (only if strictly better)
                candidates = [
                    s for s in range(ns)
                    if cfg.server_security_levels[s] >= cfg.task_security_levels[i]
                ]
                if len(candidates) > 0:
                    best_s = min(
                        candidates,
                        key=lambda s: cfg.propagation_delays[s] + safe_div(cfg.task_cpu_demands[i], cfg.cpu_capacities[s]) + safe_div(cfg.task_data_sizes[i], cfg.bandwidth_capacities[s])
                    )
                    # Deterministic condition: best_s differs from current k and delay strictly improves
                    if best_s != k:
                        new_delay = cfg.propagation_delays[best_s] + safe_div(cfg.task_cpu_demands[i], cfg.cpu_capacities[best_s]) + safe_div(cfg.task_data_sizes[i], cfg.bandwidth_capacities[best_s])
                        old_delay = cfg.propagation_delays[k] + safe_div(cfg.task_cpu_demands[i], cfg.cpu_capacities[k]) + safe_div(cfg.task_data_sizes[i], cfg.bandwidth_capacities[k])
                        if new_delay < old_delay:
                            x[i, :] = 0
                            x[i, best_s] = 1
                            f[i, :] = 0.0
                            b[i, :] = 0.0
                            f[i, best_s] = min(cfg.cpu_capacities[best_s] * 0.3, max(0.1, cfg.task_cpu_demands[i]))
                            b[i, best_s] = min(cfg.bandwidth_capacities[best_s] * 0.3, max(0.1, cfg.task_data_sizes[i]))

        repaired = Solution(x, f, b)
        repaired = self.evaluator.evaluate(repaired)
        return repaired

# ============================================================
# 6. Variation
# ============================================================

class ProblemAwareVariation:
    def __init__(self, config: RegionConfig):
        self.cfg = config
        self.F_memory = [0.5] * 10
        self.CR_memory = [0.5] * 10

    def sample_F_CR(self) -> Tuple[float, float]:
        mu_F = np.mean(self.F_memory)
        mu_CR = np.mean(self.CR_memory)
        F = np.clip(mu_F + 0.1 * np.random.standard_cauchy(), 0.1, 1.0)
        CR = np.clip(mu_CR + 0.1 * np.random.randn(), 0.1, 1.0)
        return float(F), float(CR)

    def record_success(self, F: float, CR: float):
        self.F_memory.append(F)
        self.CR_memory.append(CR)
        if len(self.F_memory) > 30:
            self.F_memory = self.F_memory[-20:]
            self.CR_memory = self.CR_memory[-20:]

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

# ============================================================
# 7. Nondomination & Diversity
# ============================================================

def fast_nondominated_filter(pop: List[Solution]) -> List[Solution]:
    pop = [p for p in pop if p is not None and p.objectives is not None and finite_array(p.objectives)]
    if len(pop) <= 1:
        return pop[:]
    nd = []
    for i, a in enumerate(pop):
        dominated_flag = False
        for j, b in enumerate(pop):
            if i == j:
                continue
            if dominates(b.objectives, a.objectives):
                dominated_flag = True
                break
        if not dominated_flag:
            nd.append(a)
    return nd

def assign_crowding(pop: List[Solution]):
    if len(pop) == 0:
        return
    if len(pop) <= 2:
        for ind in pop:
            ind.crowding_distance = 1e9
        return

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

# ============================================================
# 8. Cross-Region Elite Transfer Hub (SG-ET)
#    Terminology calibration (P0-4): the original name "Federation" actually denotes
#    similarity-gated elite transfer (SG-ET), an island-model variant.
#    The class name PersonalizedFederationHub is kept for compatibility with
#    existing experiment scripts; semantics follow this note.
# ============================================================

class PersonalizedFederationHub:
    """
    Similarity-Gated Elite Transfer Hub

    Mechanism overview:
    - extract_summary(): extracts a regional statistical summary (objective mean/variance,
      feasibility ratio, resource pressure, task profile, niche occupancy) for cross-region similarity
    - similarity(): weighted mix of 4 cosine similarities (resource pressure 0.3,
      task profile 0.2, objectives+feasibility 0.2, niche occupancy 0.3), quantifying inter-region homogeneity
    - transfer_elites(): filters source regions by a similarity threshold and migrates
      top-k elites from their feasible membranes into the target region's population

    Key differences from Federated Learning (FL):
    1. No parameter aggregation: no averaging of NN parameters or gradients
    2. No local training loop: no "local multi-step SGD x global rounds" nesting
    3. Solutions, not model parameters, are what get transferred
    4. Similarity gating loosely parallels client selection in FL, but selects transfer routes

    Writing advice: use "cross-region elite transfer" or "similarity-gated knowledge
    transfer" rather than "federated learning" to avoid terminology objections
    from reviewers.
    """
    def __init__(self, region_ids: List[int], verbose: bool = False):
        self.region_ids = region_ids
        self.summaries: Dict[int, KnowledgeSummary] = {}
        self.verbose = verbose

    def extract_summary(
        self,
        region_id: int,
        pop: List[Solution],
        cfg: RegionConfig,
        generation: int,
        ref_manager: ReferenceVectorManager
    ) -> KnowledgeSummary:
        candidates = [ind for ind in pop if ind is not None and ind.objectives is not None and finite_array(ind.objectives)]
        feasible = [ind for ind in candidates if ind.is_feasible]
        if len(feasible) == 0:
            feasible = sorted(candidates, key=lambda x: x.constraint_violation)[:max(1, len(candidates)//5)] if candidates else []

        if len(feasible) == 0:
            obj_mean = np.zeros(cfg.n_objectives)
            obj_std = np.ones(cfg.n_objectives)
            niche_occupancy = np.zeros(len(ref_manager.vectors))
        else:
            objs = np.array([ind.objectives for ind in feasible], dtype=float)
            obj_mean = np.mean(objs, axis=0)
            obj_std = np.std(objs, axis=0) + 1e-10

            norm, _, _ = ref_manager.normalize_objs(objs)
            assoc, _ = ref_manager.associate(norm)
            niche_occupancy = np.zeros(len(ref_manager.vectors))
            for k in assoc:
                niche_occupancy[k] += 1.0
            niche_occupancy = niche_occupancy / max(np.sum(niche_occupancy), 1.0)

        feasible_ratio = sum(ind.is_feasible for ind in candidates) / max(1, len(candidates)) if candidates else 0.0
        avg_cv = float(np.mean([ind.constraint_violation for ind in candidates])) if candidates else 1e6

        resource_pressure = np.array([
            np.mean(cfg.task_cpu_demands) / (np.mean(cfg.cpu_capacities) + 1e-10),
            np.mean(cfg.task_data_sizes) / (np.mean(cfg.bandwidth_capacities) + 1e-10),
            np.mean(cfg.task_deadlines),
            np.mean(cfg.task_security_levels),
        ], dtype=float)

        task_profile = np.array([
            cfg.n_tasks,
            cfg.n_servers,
            np.mean(cfg.task_cpu_demands),
            np.mean(cfg.task_data_sizes),
            np.mean(cfg.task_priorities),
        ], dtype=float)

        return KnowledgeSummary(
            region_id=region_id,
            obj_mean=obj_mean,
            obj_std=obj_std,
            feasible_ratio=feasible_ratio,
            avg_cv=avg_cv,
            resource_pressure=resource_pressure,
            task_profile=task_profile,
            niche_occupancy=niche_occupancy,
            generation=generation
        )

    def update_summary(self, summary: KnowledgeSummary):
        self.summaries[summary.region_id] = summary

    def similarity(self, rid_a: int, rid_b: int) -> float:
        if rid_a not in self.summaries or rid_b not in self.summaries:
            return 0.0

        sa = self.summaries[rid_a]
        sb = self.summaries[rid_b]

        sim1 = cosine_similarity(sa.resource_pressure, sb.resource_pressure)
        sim2 = cosine_similarity(sa.task_profile, sb.task_profile)

        va = np.concatenate([sa.obj_mean, [sa.feasible_ratio, sa.avg_cv]])
        vb = np.concatenate([sb.obj_mean, [sb.feasible_ratio, sb.avg_cv]])
        sim3 = cosine_similarity(va, vb)

        sim4 = cosine_similarity(sa.niche_occupancy, sb.niche_occupancy)

        return float(0.30 * sim1 + 0.20 * sim2 + 0.20 * sim3 + 0.30 * sim4)

    def transfer_elites(
        self,
        target_rid: int,
        region_fm: Dict[int, List[Solution]],
        topk: int,
        sim_threshold: float = 0.50
    ) -> List[Solution]:
        candidates = []
        for rid, fm in region_fm.items():
            if rid == target_rid:
                continue
            sim = self.similarity(target_rid, rid)
            # Debug: print similarity and threshold
            if hasattr(self, 'verbose') and self.verbose:
                print(f"[DEBUG] transfer_elites: target={target_rid}, source={rid}, sim={sim:.4f}, threshold={sim_threshold}, pass={sim >= sim_threshold}")
            if sim >= sim_threshold and len(fm) > 0:
                selected = sorted(
                    [x for x in fm if x.objectives is not None],
                    key=lambda x: (x.constraint_violation, np.sum(x.objectives), x.apd_score)
                )[:topk]
                candidates.extend([ind.copy() for ind in selected])
        return unique_solutions(candidates)[:topk]

# ============================================================
# 9. Dynamic Membrane & Push-Pull
# ============================================================

class DynamicDualMembraneController:
    def __init__(self, total_capacity: int):
        self.total_capacity = total_capacity

    def get_sizes(self, generation: int, max_generations: int) -> Tuple[int, int]:
        progress = generation / max(max_generations, 1)
        fm_ratio = 0.40 + 0.35 * progress
        fm_size = int(self.total_capacity * fm_ratio)
        em_size = self.total_capacity - fm_size
        fm_size = max(10, fm_size)
        em_size = max(8, em_size)
        return fm_size, em_size

class SmartPushPullController:
    def get_mode(self, generation: int, max_generations: int) -> str:
        progress = generation / max(max_generations, 1)
        if progress < 0.30:
            return "push"
        elif progress < 0.75:
            return "balance"
        else:
            return "pull"

# ============================================================
# 10. Main PFDM-CMOEA
#    Terminology calibration (P0-4): the "F" in the algorithm name originally stood for
#    "Federated", but the actual mechanism is similarity-gated elite transfer (SG-ET).
#    Spell the name out as "PFDM-CMOEA (Personalized ... Dual-Membrane CMOEA)" and
#    footnote at first occurrence that the cross-region mechanism is island-model elite transfer.
# ============================================================

class PFDM_CMOEA_PlusPlus:
    """
    PFDM-CMOEA main algorithm class

    Terminology calibration (P0-4):
    - base_federated_interval is kept for compatibility; it means the "elite-transfer interval"
    - self.federation is kept for compatibility; it holds an EliteTransferHub instance
    - current_federated_interval() is kept for compatibility; it computes the transfer period
    """
    def __init__(
        self,
        region_configs: List[RegionConfig],
        pop_size: int = 80,
        max_generations: int = 150,
        total_membrane_capacity: int = 80,
        repair_prob: float = 0.35,
        base_federated_interval: int = 6,  # P0-4: actually the "elite-transfer interval"
        elite_injection_ratio: float = 0.08,
        near_feasible_threshold_ratio: float = 0.20,
        similarity_threshold: float = 0.50,
        ref_divisions: int = 6,
        verbose: bool = True,
        print_interval: int = 10,
        transfer_decay_gen: int = -1,  # -1 = no decay; >0 halves the injection after that generation
    ):
        self.region_configs = {cfg.region_id: cfg for cfg in region_configs}
        self.region_ids = sorted(self.region_configs.keys())

        self.pop_size = pop_size
        self.max_generations = max_generations
        self.total_membrane_capacity = total_membrane_capacity
        self.repair_prob = repair_prob
        self.base_federated_interval = base_federated_interval
        self.elite_injection_ratio = elite_injection_ratio
        self.near_feasible_threshold_ratio = near_feasible_threshold_ratio
        self.similarity_threshold = similarity_threshold
        self.verbose = verbose
        self.print_interval = print_interval
        self.ref_divisions = ref_divisions
        self.transfer_decay_gen = transfer_decay_gen

        self.evaluators = {rid: EdgeComputingEvaluator(self.region_configs[rid]) for rid in self.region_ids}
        self.repairers = {rid: FastRepairOperator(self.evaluators[rid]) for rid in self.region_ids}
        self.variators = {rid: ProblemAwareVariation(self.region_configs[rid]) for rid in self.region_ids}
        self.ref_managers = {rid: ReferenceVectorManager(n_obj=3, divisions=ref_divisions) for rid in self.region_ids}

        self.dynamic_membrane = DynamicDualMembraneController(total_membrane_capacity)
        self.push_pull = SmartPushPullController()
        self.federation = PersonalizedFederationHub(self.region_ids, verbose=self.verbose)

        self.populations: Dict[int, List[Solution]] = {}
        self.feasible_membrane: Dict[int, List[Solution]] = {rid: [] for rid in self.region_ids}
        self.exploration_membrane: Dict[int, List[Solution]] = {rid: [] for rid in self.region_ids}

        self.history = {
            rid: {
                "fm_hv": [],
                "pop_hv": [],
                "nd_hv": [],
                "feasible_ratio": [],
                "best_cv": [],
                "avg_cv": [],
                "delay_mean": [],
                "energy_mean": [],
                "risk_mean": [],
                "runtime": [],
                "fm_size": [],
                "em_size": [],
            } for rid in self.region_ids
        }

    # --------------------------------------------------------
    # Initialization
    # --------------------------------------------------------
    def initialize_population(self, rid: int) -> List[Solution]:
        cfg = self.region_configs[rid]
        pop = []

        for _ in range(self.pop_size):
            x = np.zeros((cfg.n_tasks, cfg.n_servers))
            for i in range(cfg.n_tasks):
                x[i, np.random.randint(cfg.n_servers)] = 1

            cpu = np.zeros_like(x, dtype=float)
            bw = np.zeros_like(x, dtype=float)

            for i in range(cfg.n_tasks):
                k = int(np.argmax(x[i]))
                cpu[i, k] = np.random.uniform(0.1, max(0.2, cfg.cpu_capacities[k] * 0.35))
                bw[i, k] = np.random.uniform(0.1, max(0.2, cfg.bandwidth_capacities[k] * 0.35))

            ind = Solution(x, cpu, bw)
            
            # More repair attempts for rid=2 (third region of the deadline_tight scenario)
            max_repair_attempts = 3 if rid == 2 else 1
            best_ind = ind
            best_cv = ind.constraint_violation if ind.constraint_violation is not None else float('inf')
            
            for attempt in range(max_repair_attempts):
                if np.random.rand() < self.repair_prob:
                    repaired = self.repairers[rid].repair(ind)
                else:
                    repaired = self.evaluators[rid].evaluate(ind)
                
                if repaired.constraint_violation is not None and repaired.constraint_violation < best_cv:
                    best_cv = repaired.constraint_violation
                    best_ind = repaired
                    
                if repaired.is_feasible:
                    best_ind = repaired
                    break
            
            pop.append(best_ind)

        pop = unique_solutions(pop)
        pop = ensure_nonempty(pop, pop, self.pop_size)
        return [x.copy() for x in pop]

    # --------------------------------------------------------
    # Compare under constraints
    # --------------------------------------------------------
    def better_under_constraints(self, rid: int, a: Solution, b: Solution) -> bool:
        evaluator = self.evaluators[rid]

        if a.is_feasible and b.is_feasible:
            if dominates(a.objectives, b.objectives):
                return True
            if dominates(b.objectives, a.objectives):
                return False
            return float(np.sum(a.objectives)) < float(np.sum(b.objectives))

        if a.is_feasible and not b.is_feasible:
            return True
        if not a.is_feasible and b.is_feasible:
            return False

        ha = evaluator.hierarchical_violation(a)
        hb = evaluator.hierarchical_violation(b)
        if ha != hb:
            return ha < hb
        return a.constraint_violation < b.constraint_violation

    # --------------------------------------------------------
    # Elite transfer interval (P0-4 calibration: formerly "Federated interval")
    # --------------------------------------------------------
    def current_federated_interval(self, generation: int) -> int:
        progress = generation / max(self.max_generations, 1)
        return max(4, int(self.base_federated_interval * (1 + 1.5 * progress)))

    # --------------------------------------------------------
    # Fair HV
    # --------------------------------------------------------
    def compute_hv(self, pop: List[Solution], ref_point: Optional[np.ndarray] = None, samples: int = 4000, normalize=True,
                   global_min=None, global_max=None) -> float:
        feasible = [
            ind for ind in pop
            if ind is not None and ind.is_feasible and ind.objectives is not None and finite_array(ind.objectives)
        ]
        if len(feasible) == 0:
            return 0.0

        objs = np.array([ind.objectives for ind in feasible], dtype=float)
        objs = objs[np.all(np.isfinite(objs), axis=1)]
        if len(objs) == 0:
            return 0.0

        # Objective normalization: scale each objective to [0, 1]
        if normalize:
            # Use global min/max if provided; otherwise the current front's min/max
            if global_min is not None and global_max is not None:
                mins = global_min
                maxs = global_max
            else:
                mins = np.min(objs, axis=0)
                maxs = np.max(objs, axis=0)
            
            ranges = maxs - mins
            ranges[ranges < 1e-12] = 1.0  # avoid division by zero
            
            # Normalize objective values
            objs_normalized = (objs - mins) / ranges
            
            # Normalize reference points
            if ref_point is None:
                ref = np.ones(objs.shape[1]) * 1.1  # reference point after normalization
            else:
                ref = (np.array(ref_point, dtype=float) - mins) / ranges
                ref = np.maximum(ref, np.ones_like(ref) * 1.1)
        else:
            objs_normalized = objs
            mins = np.min(objs, axis=0)
            if ref_point is None:
                ref = np.max(objs, axis=0) * 1.2 + 0.1
            else:
                ref = np.array(ref_point, dtype=float)

        if np.any(ref <= np.min(objs_normalized, axis=0)):
            ref = np.maximum(ref, np.max(objs_normalized, axis=0) * 1.05 + 0.05)

        # Minimum front-size guard: with <= 4 solutions HV is unreliable; return 0
        if len(objs_normalized) <= 4:
            return 0.0

        # Normalize the reference point to [1,1,1] so that HV lies in [0,1]
        normalized_ref = np.maximum(ref, np.ones(objs.shape[1]))
        
        if len(objs_normalized) == 1:
            hv = float(np.prod(normalized_ref - objs_normalized[0]))
            hv = hv / np.prod(normalized_ref)  # normalize to [0,1]
            return 0.0 if not np.isfinite(hv) else np.clip(hv, 0.0, 1.0)

        pts = np.random.uniform(np.min(objs_normalized, axis=0), normalized_ref, size=(samples, objs_normalized.shape[1]))
        dominated_count = 0
        for p in pts:
            if np.any(np.all(objs_normalized <= p, axis=1)):
                dominated_count += 1
        # Compute HV and normalize it to [0,1]
        hv = float(dominated_count / samples)
        return 0.0 if not np.isfinite(hv) else np.clip(hv, 0.0, 1.0)

    # --------------------------------------------------------
    # IGD proxy
    # --------------------------------------------------------
    def compute_igd_proxy(self, pop: List[Solution]) -> float:
        feasible = [
            ind for ind in pop
            if ind is not None and ind.is_feasible and ind.objectives is not None and finite_array(ind.objectives)
        ]
        if len(feasible) <= 1:
            return float("inf")
        objs = np.array([ind.objectives for ind in feasible], dtype=float)
        mean_point = np.mean(objs, axis=0)
        dists = np.linalg.norm(objs - mean_point, axis=1)
        return float(np.mean(dists))

    # --------------------------------------------------------
    # reference-guided feasible selection (RVEA-like)
    # --------------------------------------------------------
    def select_feasible_by_reference(self, rid: int, feasible: List[Solution], capacity: int, generation: int) -> List[Solution]:
        if len(feasible) <= capacity:
            return [x.copy() for x in feasible]

        ref_mgr = self.ref_managers[rid]
        nd = fast_nondominated_filter(feasible)
        pool = nd if len(nd) > 0 else feasible[:]

        objs = np.array([x.objectives for x in pool], dtype=float)
        norm_objs, _, _ = ref_mgr.normalize_objs(objs)
        assoc, angles = ref_mgr.associate(norm_objs)

        niche_map = {}
        for i, ind in enumerate(pool):
            ind.ref_idx = int(assoc[i])
            ind.angle_to_ref = float(angles[i])
            ind.apd_score = ref_mgr.apd(norm_objs[i], ind.ref_idx, ind.angle_to_ref, generation, self.max_generations)
            niche_map.setdefault(ind.ref_idx, []).append(ind)

        selected = []
        # Take the APD-best in each niche first
        for k, members in niche_map.items():
            members = sorted(members, key=lambda x: (x.apd_score, np.sum(x.objectives)))
            selected.append(members[0])

        selected = unique_solutions(selected)
        if len(selected) >= capacity:
            selected = sorted(selected, key=lambda x: (x.apd_score, np.sum(x.objectives)))[:capacity]
            return [x.copy() for x in selected]

        # round-robin fill
        niche_lists = {k: sorted(v, key=lambda x: (x.apd_score, np.sum(x.objectives))) for k, v in niche_map.items()}
        ptr = {k: 1 for k in niche_lists.keys()}
        keys = list(niche_lists.keys())
        while len(selected) < capacity and len(keys) > 0:
            progress = False
            for k in keys:
                if ptr[k] < len(niche_lists[k]):
                    cand = niche_lists[k][ptr[k]]
                    ptr[k] += 1
                    if solution_signature(cand) not in {solution_signature(x) for x in selected}:
                        selected.append(cand)
                        progress = True
                    if len(selected) >= capacity:
                        break
            if not progress:
                break

        if len(selected) < capacity:
            rem = [x for x in pool if solution_signature(x) not in {solution_signature(y) for y in selected}]
            assign_crowding(rem)
            rem = sorted(rem, key=lambda x: (-x.crowding_distance, x.apd_score, np.sum(x.objectives)))
            selected.extend(rem[:capacity - len(selected)])

        return [x.copy() for x in selected[:capacity]]

    # --------------------------------------------------------
    # EM selection (C-TAEA-like + reference gap)
    # --------------------------------------------------------
    def select_exploration_by_reference(
        self,
        rid: int,
        infeasible: List[Solution],
        fm: List[Solution],
        capacity: int,
        generation: int
    ) -> List[Solution]:
        if len(infeasible) == 0:
            return []

        evaluator = self.evaluators[rid]
        ref_mgr = self.ref_managers[rid]

        infeasible = sorted(
            infeasible,
            key=lambda x: (evaluator.hierarchical_violation(x), x.constraint_violation)
        )

        cvs = np.array([x.constraint_violation for x in infeasible], dtype=float)

        # A5 ablation: ratio <= 0 -> truly disable near-feasible bias.
        # Random uniform sampling of infeasible solutions (no violation ordering).
        if self.near_feasible_threshold_ratio <= 0.0:
            pool_src = list(infeasible)
            random.shuffle(pool_src)
            return [x.copy() for x in pool_src[:capacity]]

        eps_v = np.quantile(cvs, min(max(self.near_feasible_threshold_ratio, 0.05), 0.95))
        near_feasible = [x for x in infeasible if x.constraint_violation <= eps_v + 1e-12]
        if len(near_feasible) == 0:
            near_feasible = infeasible[:max(capacity * 2, 10)]

        # Directions already covered by FM
        fm_covered = set()
        if len(fm) > 0:
            fm_objs = np.array([x.objectives for x in fm], dtype=float)
            fm_norm, _, _ = ref_mgr.normalize_objs(fm_objs)
            fm_assoc, _ = ref_mgr.associate(fm_norm)
            fm_covered = set(fm_assoc.tolist())

        # Stratify by pattern so EM is not monopolized by a single pattern
        pattern_buckets: Dict[Tuple, List[Solution]] = {}
        for ind in near_feasible:
            pat = constraint_pattern(ind, evaluator)
            pattern_buckets.setdefault(pat, []).append(ind)

        pool = []
        pattern_keys = list(pattern_buckets.keys())
        round_take = max(1, capacity // max(1, len(pattern_keys)))
        for pat in pattern_keys:
            chunk = pattern_buckets[pat][:round_take * 2]
            pool.extend(chunk)

        pool = unique_solutions(pool)
        if len(pool) < capacity:
            extra = [x for x in near_feasible if solution_signature(x) not in {solution_signature(y) for y in pool}]
            pool.extend(extra[:capacity * 2])

        pool = unique_solutions(pool)

        objs = np.array([x.objectives for x in pool], dtype=float)
        norm_objs, _, _ = ref_mgr.normalize_objs(objs)
        assoc, angles = ref_mgr.associate(norm_objs)

        for i, ind in enumerate(pool):
            ind.ref_idx = int(assoc[i])
            ind.angle_to_ref = float(angles[i])
            ind.apd_score = ref_mgr.apd(norm_objs[i], ind.ref_idx, ind.angle_to_ref, generation, self.max_generations)

        # First fill directions missing in FM
        gap_candidates = [x for x in pool if x.ref_idx not in fm_covered]
        gap_candidates = sorted(
            gap_candidates,
            key=lambda x: (evaluator.hierarchical_violation(x), x.constraint_violation, x.apd_score)
        )

        selected = gap_candidates[:capacity]
        selected = unique_solutions(selected)

        if len(selected) < capacity:
            rem = [x for x in pool if solution_signature(x) not in {solution_signature(y) for y in selected}]
            rem = sorted(
                rem,
                key=lambda x: (evaluator.hierarchical_violation(x), x.constraint_violation, x.apd_score)
            )
            selected.extend(rem[:capacity - len(selected)])

        return [x.copy() for x in selected[:capacity]]

    # --------------------------------------------------------
    # Build mating pool
    # --------------------------------------------------------
    def build_mating_pool(self, rid: int, generation: int) -> List[Solution]:
        mode = self.push_pull.get_mode(generation, self.max_generations)
        pop = self.populations[rid]
        fm = self.feasible_membrane[rid]
        em = self.exploration_membrane[rid]

        def sample_from(source, k):
            if len(source) == 0 or k <= 0:
                return []
            idxs = np.random.choice(len(source), size=min(k, len(source)), replace=len(source) < k)
            return [source[i].copy() for i in idxs]

        if mode == "push":
            n_em = int(self.pop_size * 0.40)
            n_pop = int(self.pop_size * 0.40)
            n_fm = self.pop_size - n_em - n_pop
        elif mode == "balance":
            n_em = int(self.pop_size * 0.30)
            n_pop = int(self.pop_size * 0.40)
            n_fm = self.pop_size - n_em - n_pop
        else:
            n_em = int(self.pop_size * 0.15)
            n_pop = int(self.pop_size * 0.35)
            n_fm = self.pop_size - n_em - n_pop

        mating = sample_from(em, n_em) + sample_from(pop, n_pop) + sample_from(fm, n_fm)
        mating = unique_solutions(mating)

        if len(mating) < self.pop_size:
            fallback = unique_solutions(pop + fm + em)
            mating = ensure_nonempty(mating, fallback, self.pop_size)
        return [x.copy() for x in mating]

    # --------------------------------------------------------
    # Membrane update
    # --------------------------------------------------------
    def update_membranes(self, rid: int, candidates: List[Solution], generation: int):
        fm_size, em_size = self.dynamic_membrane.get_sizes(generation, self.max_generations)

        candidates = unique_solutions([
            ind for ind in candidates
            if ind is not None and ind.objectives is not None and finite_array(ind.objectives)
        ])

        feasible = [ind.copy() for ind in candidates if ind.is_feasible]
        infeasible = [ind.copy() for ind in candidates if not ind.is_feasible]

        # FM = reference-guided feasible archive
        self.feasible_membrane[rid] = self.select_feasible_by_reference(rid, feasible, fm_size, generation)
        for ind in self.feasible_membrane[rid]:
            ind.membrane_tag = "FM"

        # EM = near-feasible + pattern + reference gap
        self.exploration_membrane[rid] = self.select_exploration_by_reference(
            rid, infeasible, self.feasible_membrane[rid], em_size, generation
        )
        for ind in self.exploration_membrane[rid]:
            ind.membrane_tag = "EM"

    # --------------------------------------------------------
    # Environmental selection
    # --------------------------------------------------------
    def environmental_selection(self, rid: int, candidates: List[Solution], generation: int) -> List[Solution]:
        evaluator = self.evaluators[rid]
        candidates = unique_solutions([
            ind for ind in candidates
            if ind is not None and ind.objectives is not None and finite_array(ind.objectives)
        ])
        if len(candidates) == 0:
            return []

        feasible = [ind for ind in candidates if ind.is_feasible]
        infeasible = [ind for ind in candidates if not ind.is_feasible]

        selected = []

        # 1) feasible ND + reference guided
        if len(feasible) > 0:
            chosen = self.select_feasible_by_reference(rid, feasible, min(self.pop_size, len(feasible)), generation)
            selected.extend(chosen)

        # 2) near-feasible directional supplement
        if len(selected) < self.pop_size and len(infeasible) > 0:
            supplement = self.select_exploration_by_reference(
                rid, infeasible, selected, self.pop_size - len(selected), generation
            )
            selected.extend(supplement)

        selected = unique_solutions(selected)

        # 3) final fallback
        if len(selected) < self.pop_size:
            rem = [x for x in candidates if solution_signature(x) not in {solution_signature(y) for y in selected}]
            rem = sorted(
                rem,
                key=lambda x: (
                    0 if x.is_feasible else 1,
                    evaluator.hierarchical_violation(x),
                    x.constraint_violation,
                    np.sum(x.objectives)
                )
            )
            selected.extend(rem[:self.pop_size - len(selected)])

        selected = unique_solutions(selected)
        if len(selected) < self.pop_size:
            selected = ensure_nonempty(selected, candidates, self.pop_size)

        return [x.copy() for x in selected[:self.pop_size]]

    # --------------------------------------------------------
    # one generation evolution
    # --------------------------------------------------------
    def evolve_region(self, rid: int, generation: int):
        start_t = time.time()
        pop = self.populations[rid]
        mating_pool = self.build_mating_pool(rid, generation)

        offspring, params = self.variators[rid].generate_offspring(pop, mating_pool)

        evaluated_offspring = []
        for child in offspring:
            if np.random.rand() < self.repair_prob:
                child = self.repairers[rid].repair(child)
            else:
                child = self.evaluators[rid].evaluate(child)
            evaluated_offspring.append(child)

        for i, child in enumerate(evaluated_offspring):
            parent = pop[i % len(pop)]
            if self.better_under_constraints(rid, child, parent):
                F, CR = params[i]
                self.variators[rid].record_success(F, CR)

        # P0-4 calibration: similarity-gated elite transfer (SG-ET) logic below
        transfer_pool = []
        interval = self.current_federated_interval(generation)
        if generation % interval == 0:
            summary = self.federation.extract_summary(
                rid,
                unique_solutions(self.populations[rid] + self.feasible_membrane[rid] + self.exploration_membrane[rid]),
                self.region_configs[rid],
                generation,
                self.ref_managers[rid]
            )
            self.federation.update_summary(summary)

            mode = self.push_pull.get_mode(generation, self.max_generations)
            if mode == "push":
                topk = max(1, int(self.pop_size * self.elite_injection_ratio))
            elif mode == "balance":
                topk = max(1, int(self.pop_size * self.elite_injection_ratio * 0.75))
            else:
                topk = max(1, int(self.pop_size * self.elite_injection_ratio * 0.5))

            # Transfer decay: halve the injection in late generations to avoid negative transfer
            if self.transfer_decay_gen > 0 and generation >= self.transfer_decay_gen:
                topk = max(1, topk // 2)

            # SG-ET: migrate source-region elites gated by the similarity threshold
            transferred = self.federation.transfer_elites(
                target_rid=rid,
                region_fm=self.feasible_membrane,
                topk=topk,
                sim_threshold=self.similarity_threshold
            )

            repaired_transfers = []
            for ind in transferred:
                repaired_transfers.append(self.repairers[rid].repair(ind))
            transfer_pool = repaired_transfers

        candidate_pool = unique_solutions(
            pop + evaluated_offspring + self.feasible_membrane[rid] + self.exploration_membrane[rid] + transfer_pool
        )
        next_pop = self.environmental_selection(rid, candidate_pool, generation)
        self.populations[rid] = next_pop
        self.update_membranes(rid, candidate_pool, generation)

        feasible_now = [ind for ind in next_pop if ind.is_feasible and ind.objectives is not None]
        if feasible_now:
            objs = np.array([ind.objectives for ind in feasible_now], dtype=float)
            delay_mean = float(np.mean(objs[:, 0]))
            energy_mean = float(np.mean(objs[:, 1]))
            risk_mean = float(np.mean(objs[:, 2]))
        else:
            delay_mean = energy_mean = risk_mean = np.nan

        self.history[rid]["feasible_ratio"].append(sum(ind.is_feasible for ind in next_pop) / max(1, len(next_pop)))
        self.history[rid]["best_cv"].append(min(ind.constraint_violation for ind in next_pop) if next_pop else 1e18)
        self.history[rid]["avg_cv"].append(float(np.mean([ind.constraint_violation for ind in next_pop])) if next_pop else 1e18)
        self.history[rid]["delay_mean"].append(delay_mean)
        self.history[rid]["energy_mean"].append(energy_mean)
        self.history[rid]["risk_mean"].append(risk_mean)
        self.history[rid]["runtime"].append(time.time() - start_t)
        self.history[rid]["fm_size"].append(len(self.feasible_membrane[rid]))
        self.history[rid]["em_size"].append(len(self.exploration_membrane[rid]))

        # P1-3: record per-generation HV for convergence curves
        ref = self._prior_ref_points.get(rid) if hasattr(self, '_prior_ref_points') else None
        bounds = self._prior_norm_bounds.get(rid) if hasattr(self, '_prior_norm_bounds') else None
        g_min = bounds[0] if bounds else None
        g_max = bounds[1] if bounds else None

        fm_feasible = [x for x in self.feasible_membrane[rid] if x.is_feasible and x.objectives is not None and finite_array(x.objectives)]
        pop_feasible = [x for x in next_pop if x.is_feasible and x.objectives is not None and finite_array(x.objectives)]
        nd_feasible = fast_nondominated_filter(pop_feasible) if pop_feasible else []

        self.history[rid]["fm_hv"].append(self.compute_hv(fm_feasible, ref_point=ref, global_min=g_min, global_max=g_max) if fm_feasible else 0.0)
        self.history[rid]["pop_hv"].append(self.compute_hv(pop_feasible, ref_point=ref, global_min=g_min, global_max=g_max) if pop_feasible else 0.0)
        self.history[rid]["nd_hv"].append(self.compute_hv(nd_feasible, ref_point=ref, global_min=g_min, global_max=g_max) if nd_feasible else 0.0)

    # --------------------------------------------------------
    # run
    # --------------------------------------------------------
    def run(self) -> Dict[int, List[Solution]]:
        if self.verbose:
            print("=" * 100)
            print("PFDM-CMOEA starts")
            print(f"Regions={len(self.region_ids)} | PopSize={self.pop_size} | MaxGen={self.max_generations}")
            print(f"EliteTransfer: interval={self.base_federated_interval}, "  # P0-4: SG-ET parameters
                  f"injection_ratio={self.elite_injection_ratio}, sim_thresh={self.similarity_threshold}")
            print("=" * 100)

        # P1-3: initialize prior reference points and bounds for HV tracking
        _cfg_list = list(self.region_configs.values())
        self._prior_ref_points = build_prior_reference_points(_cfg_list)
        self._prior_norm_bounds = build_prior_normalization_bounds(_cfg_list)

        global_start = time.time()

        for rid in self.region_ids:
            pop = self.initialize_population(rid)
            self.populations[rid] = pop
            self.update_membranes(rid, pop, 0)

            summary = self.federation.extract_summary(
                rid, pop, self.region_configs[rid], 0, self.ref_managers[rid]
            )
            self.federation.update_summary(summary)

        for gen in range(1, self.max_generations + 1):
            for rid in self.region_ids:
                self.evolve_region(rid, gen)

            if self.verbose and (gen == 1 or gen % self.print_interval == 0 or gen == self.max_generations):
                print(f"\n[Gen {gen}/{self.max_generations}] elapsed={time.time()-global_start:.2f}s")
                for rid in self.region_ids:
                    pop = self.populations[rid]
                    feas = sum(ind.is_feasible for ind in pop)
                    best_cv = min(ind.constraint_violation for ind in pop) if pop else 1e18
                    print(
                        f" Region {rid}: feasible={feas}/{len(pop)}, best_cv={best_cv:.6f}, "
                        f"FM={len(self.feasible_membrane[rid])}, EM={len(self.exploration_membrane[rid])}"
                    )

        if self.verbose:
            print("=" * 100)
            print(f"PFDM-CMOEA finished in {time.time()-global_start:.2f}s")
            print("=" * 100)

        return {rid: [x.copy() for x in self.feasible_membrane[rid]] for rid in self.region_ids}

    # --------------------------------------------------------
    # extract final population ND-feasible front
    # --------------------------------------------------------
    def extract_population_nd_front(self, rid: int) -> List[Solution]:
        pop = self.populations.get(rid, [])
        feasible = [x for x in pop if x.is_feasible and x.objectives is not None and finite_array(x.objectives)]
        nd = fast_nondominated_filter(feasible)
        return [x.copy() for x in nd]

    # --------------------------------------------------------
    # summarize
    # --------------------------------------------------------
    def summarize(
        self,
        ref_points: Optional[Dict[int, np.ndarray]] = None,
        use_population_front: bool = True,
        global_min=None,
        global_max=None
    ) -> Dict[int, Dict[str, Any]]:
        summary = {}
        for rid in self.region_ids:
            if use_population_front:
                front = self.extract_population_nd_front(rid)
            else:
                front = [x.copy() for x in self.feasible_membrane[rid]]

            pop = self.populations.get(rid, [])
            feasible_pop_count = sum(1 for x in pop if x.is_feasible and x.objectives is not None and finite_array(x.objectives))
            
            feasible_front = [x for x in front if x.is_feasible and x.objectives is not None and finite_array(x.objectives)]
            ref = ref_points[rid] if (ref_points is not None and rid in ref_points) else None

            # P0-2: accept per-region bounds (dict) or a single shared array
            g_min = global_min.get(rid) if isinstance(global_min, dict) else global_min
            g_max = global_max.get(rid) if isinstance(global_max, dict) else global_max
            item = {
                "front_size": len(front),
                "feasible_count": len(feasible_front),  # feasible solutions in the front
                "pop_size": len(pop),
                "feasible_pop_count": feasible_pop_count,  # feasible solutions in the population (reference)
                "hv": self.compute_hv(feasible_front, ref_point=ref, normalize=True, 
                                      global_min=g_min, global_max=g_max) if feasible_front else 0.0,
                "igd_proxy": self.compute_igd_proxy(feasible_front) if feasible_front else float("inf"),
            }
            if feasible_front:
                objs = np.array([ind.objectives for ind in feasible_front], dtype=float)
                item["delay_mean"] = float(np.mean(objs[:, 0]))
                item["energy_mean"] = float(np.mean(objs[:, 1]))
                item["risk_mean"] = float(np.mean(objs[:, 2]))
            else:
                item["delay_mean"] = np.nan
                item["energy_mean"] = np.nan
                item["risk_mean"] = np.nan
            summary[rid] = item
        return summary

# ============================================================
# 11. Baselines
#    P0-4 calibration: variant names "Federation/NoFederation" below actually mean
#    "Elite Transfer/No Transfer"; original names kept for script compatibility
# ============================================================

class IndependentEA:
    """
    No cross-region elite transfer (No Transfer); dual membranes and reference-vector
    selection are retained, isolating the effect of the elite-transfer mechanism
    """
    def __init__(self, region_configs: List[RegionConfig], pop_size=80, max_generations=100, verbose=False):
        self.algo = PFDM_CMOEA_PlusPlus(
            region_configs=region_configs,
            pop_size=pop_size,
            max_generations=max_generations,
            total_membrane_capacity=80,
            repair_prob=0.35,
            base_federated_interval=10**9,
            elite_injection_ratio=0.0,
            similarity_threshold=2.0,
            verbose=verbose
        )

    def run(self):
        return self.algo.run()

    def summarize(self, ref_points=None, global_min=None, global_max=None):
        return self.algo.summarize(ref_points=ref_points, use_population_front=True,
                                   global_min=global_min, global_max=global_max)

class GlobalSharingEA:
    """
    Global elite sharing (Global Sharing): no personalized similarity gating;
    elites are transferred unconditionally among all regions
    """
    def __init__(self, region_configs: List[RegionConfig], pop_size=80, max_generations=100, verbose=False):
        self.algo = PFDM_CMOEA_PlusPlus(
            region_configs=region_configs,
            pop_size=pop_size,
            max_generations=max_generations,
            total_membrane_capacity=80,
            repair_prob=0.35,
            base_federated_interval=5,
            elite_injection_ratio=0.10,
            similarity_threshold=-1.0,
            verbose=verbose
        )

    def run(self):
        return self.algo.run()

    def summarize(self, ref_points=None, global_min=None, global_max=None):
        return self.algo.summarize(ref_points=ref_points, use_population_front=True,
                                   global_min=global_min, global_max=global_max)

class NoReferenceNichingEA:
    """
    baseline: removes reference-vector niching, degrading to crowding-dominated selection
    """
    def __init__(self, region_configs: List[RegionConfig], pop_size=80, max_generations=100, verbose=False):
        self.algo = PFDM_CMOEA_PlusPlus(
            region_configs=region_configs,
            pop_size=pop_size,
            max_generations=max_generations,
            verbose=verbose
        )

        # monkey patch
        def fallback_select_feasible(rid, feasible, capacity, generation):
            if len(feasible) <= capacity:
                return [x.copy() for x in feasible]
            nd = fast_nondominated_filter(feasible)
            assign_crowding(nd)
            nd = sorted(nd, key=lambda x: (-x.crowding_distance, np.sum(x.objectives)))
            return [x.copy() for x in nd[:capacity]]

        self.algo.select_feasible_by_reference = fallback_select_feasible

    def run(self):
        return self.algo.run()

    def summarize(self, ref_points=None, global_min=None, global_max=None):
        return self.algo.summarize(ref_points=ref_points, use_population_front=True,
                                   global_min=global_min, global_max=global_max)

class CTAEAInspiredEA:
    """
    baseline: emphasizes the dual membrane but disables transfer (C-TAEA-style local dual archive)
    """
    def __init__(self, region_configs: List[RegionConfig], pop_size=80, max_generations=100, verbose=False):
        self.algo = PFDM_CMOEA_PlusPlus(
            region_configs=region_configs,
            pop_size=pop_size,
            max_generations=max_generations,
            total_membrane_capacity=100,
            repair_prob=0.35,
            base_federated_interval=10**9,
            elite_injection_ratio=0.0,
            similarity_threshold=2.0,
            verbose=verbose
        )

    def run(self):
        return self.algo.run()

    def summarize(self, ref_points=None, global_min=None, global_max=None):
        return self.algo.summarize(ref_points=ref_points, use_population_front=True,
                                   global_min=global_min, global_max=global_max)

class RVEAInspiredEA:
    """
    baseline: emphasizes reference vectors and APD, but no transfer and a weaker EM
    """
    def __init__(self, region_configs: List[RegionConfig], pop_size=80, max_generations=100, verbose=False):
        self.algo = PFDM_CMOEA_PlusPlus(
            region_configs=region_configs,
            pop_size=pop_size,
            max_generations=max_generations,
            total_membrane_capacity=40,  # weakened EM
            repair_prob=0.30,
            base_federated_interval=10**9,
            elite_injection_ratio=0.0,
            similarity_threshold=2.0,
            verbose=verbose
        )

    def run(self):
        return self.algo.run()

    def summarize(self, ref_points=None, global_min=None, global_max=None):
        return self.algo.summarize(ref_points=ref_points, use_population_front=True,
                                   global_min=global_min, global_max=global_max)

# ============================================================
# 12. Scenario Factory
# ============================================================

class ScenarioFactory:
    @staticmethod
    def _make_cfg(region_id, n_tasks, n_servers,
                  cpu_cap_range, bw_cap_range,
                  task_cpu_range, task_data_range, deadline_range,
                  task_sec_range, server_sec_range,
                  priority_range=(0.5, 2.0),
                  delay_range=(0.01, 0.15),
                  critical_security_threshold: int = 4):
        return RegionConfig(
            region_id=region_id,
            n_tasks=n_tasks,
            n_servers=n_servers,
            cpu_capacities=np.random.uniform(*cpu_cap_range, n_servers),
            bandwidth_capacities=np.random.uniform(*bw_cap_range, n_servers),
            task_cpu_demands=np.random.uniform(*task_cpu_range, n_tasks),
            task_data_sizes=np.random.uniform(*task_data_range, n_tasks),
            task_deadlines=np.random.uniform(*deadline_range, n_tasks),
            task_priorities=np.random.uniform(*priority_range, n_tasks),
            task_security_levels=np.random.randint(task_sec_range[0], task_sec_range[1] + 1, n_tasks),
            server_security_levels=np.random.randint(server_sec_range[0], server_sec_range[1] + 1, n_servers),
            propagation_delays=np.random.uniform(*delay_range, n_servers),
            critical_security_threshold=critical_security_threshold,
        energy_coeff_compute=1e-9,  # P1-1: coefficient adapted to the f^3 model
        )

    @staticmethod
    def small_low(seed=42):
        set_seed(seed)
        return [
            ScenarioFactory._make_cfg(i, 8, 4, (12, 24), (20, 50), (0.3, 1.2), (0.05, 0.8), (5, 20), (1, 2), (1, 4),
                                      critical_security_threshold=3)
            for i in range(3)
        ]

    @staticmethod
    def medium(seed=123):
        set_seed(seed)
        return [
            ScenarioFactory._make_cfg(i, 15, 6, (8, 18), (15, 35), (0.5, 2.5), (0.1, 1.5), (2, 10), (1, 4), (1, 4),
                                      critical_security_threshold=4)
            for i in range(4)
        ]

    @staticmethod
    def large_high(seed=456):
        set_seed(seed)
        return [
            ScenarioFactory._make_cfg(i, 25, 8, (5, 10), (8, 22), (0.8, 3.0), (0.3, 2.0), (1, 5), (1, 4), (1, 3),
                                      critical_security_threshold=4)
            for i in range(3)
        ]

    @staticmethod
    def high_heterogeneity(seed=789):
        set_seed(seed)
        return [
            ScenarioFactory._make_cfg(0, 20, 3, (20, 35), (30, 60), (0.2, 0.8), (0.05, 0.5), (3, 12), (1, 2), (3, 5),
                                      critical_security_threshold=4),
            ScenarioFactory._make_cfg(1, 8, 8, (5, 10), (10, 25), (1.0, 3.0), (0.5, 1.5), (2, 8), (1, 3), (1, 3),
                                      critical_security_threshold=4),
            ScenarioFactory._make_cfg(2, 12, 5, (8, 15), (15, 30), (0.5, 2.0), (0.2, 1.5), (2, 10), (1, 4), (2, 4),
                                      critical_security_threshold=4),
        ]

    @staticmethod
    def security_sensitive(seed=202):
        set_seed(seed)
        # Scheme-A key scenario: high-security tasks (3-5) + low-security servers (1-3) -> non-zero f3 range
        return [
            ScenarioFactory._make_cfg(i, 14, 5, (8, 16), (12, 28), (0.5, 2.0), (0.1, 1.2), (2, 8), (3, 5), (1, 3),
                                      critical_security_threshold=4)
            for i in range(3)
        ]

    @staticmethod
    def deadline_tight(seed=303):
        set_seed(seed)
        return [
            ScenarioFactory._make_cfg(i, 14, 5, (8, 16), (12, 28), (0.5, 2.5), (0.1, 1.5), (0.8, 3.0), (1, 3), (1, 4),
                                      critical_security_threshold=3)
            for i in range(3)
        ]

    @staticmethod
    def transfer_friendly(seed=606):
        """Same dimensionality (15 tasks x 6 servers) + heterogeneous distribution + asymmetric difficulty.

        Design goal: give SG-ET elite transfer a genuine information gain:
        - Same dimensionality: solution matrices transfer directly, no dimension reset in repair
        - Different distributions: regions differ in cpu/bw/deadline/security, so gating discriminates
        - Asymmetric difficulty: region 0 is easy; regions 1/3 are tight (hard),
          so hard regions warm-start from easy-region elites, maximizing transfer benefit
        """
        set_seed(seed)
        return [
            # Region 0: easy -- loose resources, generous deadlines, low security demands
            ScenarioFactory._make_cfg(0, 15, 6, (14, 22), (26, 46), (0.4, 1.5), (0.1, 0.8), (5, 12),
                                      (1, 2), (3, 5), critical_security_threshold=4),
            # Region 1: hard -- tight resources, tight deadlines, high security demands
            ScenarioFactory._make_cfg(1, 15, 6, (6, 12), (10, 20), (0.8, 2.5), (0.3, 1.5), (1.5, 4),
                                      (2, 5), (1, 3), critical_security_threshold=4),
            # Region 2: medium
            ScenarioFactory._make_cfg(2, 15, 6, (10, 16), (18, 30), (0.5, 2.0), (0.2, 1.0), (3, 7),
                                      (1, 4), (2, 4), critical_security_threshold=4),
            # Region 3: hard -- tight, different bottleneck than region 1 (looser deadlines, tight bw, high load)
            ScenarioFactory._make_cfg(3, 15, 6, (8, 14), (8, 16), (0.7, 2.2), (0.4, 1.6), (2, 5),
                                      (1, 4), (2, 4), critical_security_threshold=4),
        ]

    @staticmethod
    def transfer_friendly_hard(seed=707):
        """Same dimensionality (15 x 6) + heterogeneous distribution + strongly asymmetric difficulty (hard).

        Tightens the hard-region constraints further than transfer_friendly, so feasible
        solutions appear tens of generations later when evolving independently, while
        region 0 still converges fast -- making SG-ET's warm-start value measurable:
        - Hard region 1: very low CPU capacity + very tight deadlines + high load
        - Hard region 3: extremely tight bandwidth + tight deadlines + high load
        - Region 2: medium difficulty
        - Region 0: loose, acts as the elite source
        """
        set_seed(seed)
        return [
            # Region 0: easy -- loose resources, generous deadlines
            ScenarioFactory._make_cfg(0, 15, 6, (16, 24), (28, 48), (0.4, 1.4), (0.1, 0.7), (5, 12),
                                      (1, 2), (3, 5), critical_security_threshold=4),
            # Region 1: hard -- tight CPU + fairly tight deadlines + security mismatch
            ScenarioFactory._make_cfg(1, 15, 6, (7, 12), (12, 22), (0.8, 2.4), (0.2, 1.2), (1.2, 3.5),
                                      (1, 4), (1, 3), critical_security_threshold=4),
            # Region 2: medium
            ScenarioFactory._make_cfg(2, 15, 6, (9, 14), (16, 28), (0.5, 2.0), (0.2, 1.0), (3, 7),
                                      (1, 4), (2, 4), critical_security_threshold=4),
            # Region 3: hard -- tight bandwidth + fairly tight deadlines + large data volume
            ScenarioFactory._make_cfg(3, 15, 6, (8, 12), (7, 13), (0.6, 2.2), (0.4, 1.6), (1.2, 3.5),
                                      (1, 4), (2, 4), critical_security_threshold=4),
        ]

    @staticmethod
    def transfer_friendly_mentor2(seed=909):
        """Same-constraint-family progressive-mentor scenario -- mentors only 1.4-1.5x looser than students.

        Improvement over mentor v1: mentor server capacity exceeds the students' by only 40-50%
        (instead of 2-3x), so that:
        - Mentors still converge faster than students (larger feasible space)
        - But mentor feasible solutions lie in the students' constraint regime
        - Transferred offload patterns (co-location structure) need only minor repair
        - Avoids v1's negative transfer where loose mentor solutions were heavily rebuilt
        """
        set_seed(seed)
        deadline = (1.5, 4.0)       # tight deadlines, identical across regions
        task_cpu = (0.5, 2.0)       # task CPU demand, identical across regions
        task_data = (0.2, 1.2)      # task data size, identical across regions
        task_sec = (1, 3)
        server_sec = (2, 4)
        return [
            # Region 0: mentor -- slightly wider CPU and bandwidth (~45% more than students)
            ScenarioFactory._make_cfg(0, 15, 6, (8.5, 13), (12, 18), task_cpu, task_data, deadline,
                                      task_sec, server_sec, critical_security_threshold=4),
            # Region 1: student -- tight CPU (same bottleneck type, same deadline family)
            ScenarioFactory._make_cfg(1, 15, 6, (5.5, 9), (8, 13), task_cpu, task_data, deadline,
                                      task_sec, server_sec, critical_security_threshold=4),
            # Region 2: mentor -- slightly wider bandwidth (~45% more than students)
            ScenarioFactory._make_cfg(2, 15, 6, (8, 12), (14, 20), task_cpu, task_data, deadline,
                                      task_sec, server_sec, critical_security_threshold=4),
            # Region 3: student -- tight bandwidth (same bottleneck type, same deadline family)
            ScenarioFactory._make_cfg(3, 15, 6, (6.5, 10), (5.5, 9), task_cpu, task_data, deadline,
                                      task_sec, server_sec, critical_security_threshold=4),
        ]

    @staticmethod
    def transfer_friendly_mentor(seed=808):
        """Same-constraint-family mentor scenario -- gives SG-ET transfer real value.

        Core design: all regions share the same tight deadline family (1.5, 4.0)
        and the same task profile (CPU/data/security mix); only server capacity differs:
        - Mentor regions (0/2): ample capacity -> fast convergence even under tight
          deadlines (ample resources mean short computing times, deadlines easily met)
        - Student regions (1/3): tight capacity -> sparse feasible solutions, slow alone

        Warm-start value of transfer:
        - The mentor's converged offload pattern encodes constraint-aware knowledge of
          which tasks can be co-located -- reusable across the tight-deadline family
        - After transfer, repair only fixes capacity violations; co-location is preserved
        - Contrast: easy-region solutions with deadlines 5-12 are irrelevant to hard
          regions with deadlines 1.2-3.5 -- loose patterns get destroyed by repair
        """
        set_seed(seed)
        # Shared constraint-family parameters
        deadline = (1.5, 4.0)       # tight deadlines, identical across regions
        task_cpu = (0.5, 2.0)       # task CPU demand, identical across regions
        task_data = (0.2, 1.2)      # task data size, identical across regions
        task_sec = (1, 3)
        server_sec = (2, 4)
        return [
            # Region 0: mentor (easy) -- ample CPU and bandwidth, fast convergence
            ScenarioFactory._make_cfg(0, 15, 6, (18, 26), (30, 45), task_cpu, task_data, deadline,
                                      task_sec, server_sec, critical_security_threshold=4),
            # Region 1: student (hard) -- very tight CPU + tight bandwidth, slow alone
            ScenarioFactory._make_cfg(1, 15, 6, (5.5, 9.5), (8, 14), task_cpu, task_data, deadline,
                                      task_sec, server_sec, critical_security_threshold=4),
            # Region 2: mentor (easy) -- especially ample bandwidth, different bottleneck
            ScenarioFactory._make_cfg(2, 15, 6, (14, 21), (32, 48), task_cpu, task_data, deadline,
                                      task_sec, server_sec, critical_security_threshold=4),
            # Region 3: student (hard) -- extremely tight bandwidth, different bottleneck
            ScenarioFactory._make_cfg(3, 15, 6, (8, 12), (5.5, 10), task_cpu, task_data, deadline,
                                      task_sec, server_sec, critical_security_threshold=4),
        ]

    @staticmethod
    def bandwidth_bottleneck(seed=404):
        set_seed(seed)
        return [
            ScenarioFactory._make_cfg(i, 16, 6, (10, 18), (4, 10), (0.5, 2.2), (0.5, 2.0), (2, 8), (1, 4), (1, 4),
                                      critical_security_threshold=4)
            for i in range(3)
        ]

    @staticmethod
    def cpu_bottleneck(seed=505):
        set_seed(seed)
        return [
            ScenarioFactory._make_cfg(i, 16, 6, (3, 7), (15, 30), (1.0, 3.5), (0.1, 1.0), (2, 8), (1, 4), (1, 4),
                                      critical_security_threshold=4)
            for i in range(3)
        ]

    @staticmethod
    def sparse_feasible(seed=606):
        set_seed(seed)
        return [
            ScenarioFactory._make_cfg(i, 18, 5, (3, 6), (5, 10), (1.2, 3.5), (0.8, 2.2), (0.8, 2.5), (3, 5), (1, 3),
                                      critical_security_threshold=4)
            for i in range(3)
        ]

    @staticmethod
    def multi_bottleneck_extreme(seed=707):
        set_seed(seed)
        return [
            ScenarioFactory._make_cfg(i, 22, 6, (2.5, 6.0), (4, 9), (1.5, 4.0), (0.8, 2.5), (0.8, 2.0), (3, 5), (1, 3), delay_range=(0.03, 0.20),
                                      critical_security_threshold=4)
            for i in range(3)
        ]

    @staticmethod
    def cross_region_imbalance(seed=808):
        set_seed(seed)
        return [
            ScenarioFactory._make_cfg(0, 30, 4, (8, 12), (10, 18), (0.8, 3.0), (0.3, 1.8), (1.5, 5), (1, 4), (1, 3),
                                      critical_security_threshold=4),
            ScenarioFactory._make_cfg(1, 10, 8, (10, 22), (18, 35), (0.3, 1.0), (0.05, 0.8), (3, 12), (1, 3), (2, 5),
                                      critical_security_threshold=4),
            ScenarioFactory._make_cfg(2, 16, 5, (5, 14), (8, 20), (0.5, 2.2), (0.2, 1.6), (2, 8), (2, 5), (1, 4),
                                      critical_security_threshold=4),
        ]

    @staticmethod
    def asymmetric_security_deadline(seed=909):
        set_seed(seed)
        # Extreme security asymmetry: high-security tasks (4-5) + low-security servers (1-2)
        return [
            ScenarioFactory._make_cfg(0, 18, 5, (8, 16), (10, 25), (0.5, 2.5), (0.1, 1.5), (0.8, 3.2), (4, 5), (1, 2),
                                      critical_security_threshold=4),
            ScenarioFactory._make_cfg(1, 18, 5, (8, 16), (10, 25), (0.5, 2.5), (0.1, 1.5), (3, 10), (1, 2), (1, 3),
                                      critical_security_threshold=4),
            ScenarioFactory._make_cfg(2, 18, 5, (8, 16), (10, 25), (0.5, 2.5), (0.1, 1.5), (1, 4), (3, 5), (2, 4),
                                      critical_security_threshold=4),
        ]

    @staticmethod
    def all_scenarios():
        return {
            "small_low": ScenarioFactory.small_low(),
            "medium": ScenarioFactory.medium(),
            "large_high": ScenarioFactory.large_high(),
            "high_heterogeneity": ScenarioFactory.high_heterogeneity(),
            "security_sensitive": ScenarioFactory.security_sensitive(),
            "deadline_tight": ScenarioFactory.deadline_tight(),
            "bandwidth_bottleneck": ScenarioFactory.bandwidth_bottleneck(),
            "cpu_bottleneck": ScenarioFactory.cpu_bottleneck(),
            "sparse_feasible": ScenarioFactory.sparse_feasible(),
            "multi_bottleneck_extreme": ScenarioFactory.multi_bottleneck_extreme(),
            "cross_region_imbalance": ScenarioFactory.cross_region_imbalance(),
            "asymmetric_security_deadline": ScenarioFactory.asymmetric_security_deadline(),
        }

# ============================================================
# 13. Benchmark Helpers
# ============================================================

def format_summary(name: str, summary: Dict[int, Dict[str, Any]]):
    print("\n" + "-" * 100)
    print(f"Scenario: {name}")
    print("-" * 100)
    avg_hv = []
    avg_feas = []
    for rid, item in summary.items():
        print(
            f"Region {rid}: Front={item['front_size']}, feasible={item['feasible_count']}, "
            f"HV={item['hv']:.6f}, IGDproxy={item['igd_proxy']:.6f}, "
            f"Delay={item['delay_mean']:.4f}, Energy={item['energy_mean']:.6f}, Risk={item['risk_mean']:.4f}"
        )
        avg_hv.append(item["hv"])
        avg_feas.append(item["feasible_count"] / max(1, item["front_size"]))
    print(f"Average HV={np.mean(avg_hv):.6f}, Average Feasible Ratio in Front={np.mean(avg_feas):.4f}")

def collect_front_objectives(summary_source: Dict[int, List[Solution]]) -> Dict[int, List[np.ndarray]]:
    out = {}
    for rid, front in summary_source.items():
        objs = []
        for ind in front:
            if ind.is_feasible and ind.objectives is not None and finite_array(ind.objectives):
                objs.append(ind.objectives.copy())
        out[rid] = objs
    return out

def build_fair_reference_points(all_algo_fronts: Dict[str, Dict[int, List[Solution]]]) -> Dict[int, np.ndarray]:
    """Legacy method: pooled algorithm-output worst x 1.2 + 0.1. Kept as a fallback."""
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


def build_prior_reference_points(configs: List[RegionConfig]) -> Dict[int, np.ndarray]:
    """
    P0-2: build algorithm-independent HV reference points from problem priors.
    
    Nadir points are derived from problem parameters, not from any algorithm's output:
    - z1_nadir (delay bound): sum(task_priorities * task_deadlines)
      Rationale: feasible solutions satisfy C4 (per-task delay <= deadline), so total weighted delay <= sum(p_i * d_i)
    - z2_nadir (energy bound): energy_coeff * sum(max_cpu_cap^3 * task_cpu_demands)
                           + energy_coeff_transmit * sum(task_data_sizes * max_bw_cap)
      Rationale: maximum energy occurs when all tasks saturate CPU/bandwidth
    - z3_nadir (risk bound): max(task_security_levels) * sum(task_priorities)
      Rationale: under Scheme A each task's max risk = max(sec_level_diff) * priority; the sum bounds the total
    
    Returns per-region reference points (nadir x 1.1) shared by all algorithms, removing circular dependence.
    """
    per_region = {}
    for cfg in configs:
        rid = cfg.region_id
        # z1: total weighted delay bound
        z1_nadir = float(np.sum(cfg.task_priorities * cfg.task_deadlines))
        
        # z2: total energy bound (P ~ f^3 model)
        max_cpu = float(np.max(cfg.cpu_capacities))
        max_bw = float(np.max(cfg.bandwidth_capacities))
        z2_nadir = (
            cfg.energy_coeff_compute * float(np.sum((max_cpu ** 3) * cfg.task_cpu_demands))
            + cfg.energy_coeff_transmit * float(np.sum(cfg.task_data_sizes * max_bw))
        )
        
        # z3: total security-risk bound (Scheme A: soft risk objective)
        max_sec_level = float(np.max(cfg.task_security_levels))
        z3_nadir = max_sec_level * float(np.sum(cfg.task_priorities))
        
        # Reference point = nadir x 1.1 (slightly above the nadir so front solutions have HV > 0)
        per_region[rid] = np.array([z1_nadir * 1.1, z2_nadir * 1.1, z3_nadir * 1.1], dtype=float)
    
    return per_region


def build_prior_normalization_bounds(configs: List[RegionConfig]) -> Dict[int, Tuple[np.ndarray, np.ndarray]]:
    """
    P0-2: return per-region (ideal, nadir) bounds for HV normalization.
    ideal = [0, 0, 0] (ideal point)
    nadir = worst objective values derived from problem priors
    """
    bounds = {}
    for cfg in configs:
        rid = cfg.region_id
        # Ideal point: utopian best values
        z1_ideal = 0.0
        z2_ideal = 0.0
        z3_ideal = 0.0
        
        # Nadir point: derived from problem bounds
        z1_nadir = float(np.sum(cfg.task_priorities * cfg.task_deadlines))
        max_cpu = float(np.max(cfg.cpu_capacities))
        max_bw = float(np.max(cfg.bandwidth_capacities))
        z2_nadir = (
            cfg.energy_coeff_compute * float(np.sum((max_cpu ** 3) * cfg.task_cpu_demands))
            + cfg.energy_coeff_transmit * float(np.sum(cfg.task_data_sizes * max_bw))
        )
        max_sec_level = float(np.max(cfg.task_security_levels))
        z3_nadir = max_sec_level * float(np.sum(cfg.task_priorities))
        
        # Ensure nadir > ideal
        nadir = np.array([max(z1_nadir, 1e-6), max(z2_nadir, 1e-12), max(z3_nadir, 1e-6)], dtype=float)
        ideal = np.array([z1_ideal, z2_ideal, z3_ideal], dtype=float)
        bounds[rid] = (ideal, nadir)
    
    return bounds

# ============================================================
# 14. Run Single Scenario
# ============================================================

def run_single_scenario(
    scenario_name: str,
    configs: List[RegionConfig],
    pop_size: int = 80,
    max_generations: int = 80,
    verbose: bool = True,
    repeats: int = 5
):
    all_summaries = []
    all_fronts = {}
    
    for i in range(repeats):
        if verbose:
            print(f"\n{'='*60}")
            print(f"Repeat {i+1}/{repeats}")
            print(f"{'='*60}")
        
        set_seed(42 + i)
        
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
        algo.run()
        raw_fronts = {rid: algo.extract_population_nd_front(rid) for rid in algo.region_ids}
        # P0-2: use prior-based (algorithm-independent) reference points
        ref_points = build_prior_reference_points(configs)
        norm_bounds = build_prior_normalization_bounds(configs)
        global_min = {rid: norm_bounds[rid][0] for rid in norm_bounds}
        global_max = {rid: norm_bounds[rid][1] for rid in norm_bounds}
        summary = algo.summarize(ref_points=ref_points, use_population_front=True,
                                 global_min=global_min, global_max=global_max)
        all_summaries.append(summary)
        all_fronts[i] = raw_fronts
    
    # Compute mean and standard deviation
    if repeats > 1:
        print(f"\n{'='*100}")
        print(f"Scenario: {scenario_name} - Summary over {repeats} repeats")
        print(f"{'='*100}")
        
        combined_summary = {}
        for rid in all_summaries[0].keys():
            hv_list = [s[rid]['hv'] for s in all_summaries]
            igd_list = [s[rid]['igd_proxy'] for s in all_summaries]
            delay_list = [s[rid]['delay_mean'] for s in all_summaries]
            energy_list = [s[rid]['energy_mean'] for s in all_summaries]
            risk_list = [s[rid]['risk_mean'] for s in all_summaries]
            
            combined_summary[rid] = {
                'hv_mean': float(np.mean(hv_list)),
                'hv_std': float(np.std(hv_list)),
                'igd_proxy_mean': float(np.mean(igd_list)),
                'igd_proxy_std': float(np.std(igd_list)),
                'delay_mean': float(np.mean(delay_list)),
                'delay_std': float(np.std(delay_list)),
                'energy_mean': float(np.mean(energy_list)),
                'energy_std': float(np.std(energy_list)),
                'risk_mean': float(np.mean(risk_list)),
                'risk_std': float(np.std(risk_list)),
                'feasible_count': int(np.mean([s[rid]['feasible_count'] for s in all_summaries])),
                'front_size': int(np.mean([s[rid]['front_size'] for s in all_summaries]))
            }
            
            print(f"Region {rid}:")
            print(f"  Front={combined_summary[rid]['front_size']}, Feasible={combined_summary[rid]['feasible_count']}")
            print(f"  HV={combined_summary[rid]['hv_mean']:.6f} ± {combined_summary[rid]['hv_std']:.6f}")
            print(f"  IGDproxy={combined_summary[rid]['igd_proxy_mean']:.6f} ± {combined_summary[rid]['igd_proxy_std']:.6f}")
            print(f"  Delay={combined_summary[rid]['delay_mean']:.4f} ± {combined_summary[rid]['delay_std']:.4f}")
            print(f"  Energy={combined_summary[rid]['energy_mean']:.6f} ± {combined_summary[rid]['energy_std']:.6f}")
            print(f"  Risk={combined_summary[rid]['risk_mean']:.4f} ± {combined_summary[rid]['risk_std']:.4f}")
        
        avg_hv = [s['hv_mean'] for s in combined_summary.values()]
        avg_feas = [s['feasible_count'] / max(1, s['front_size']) for s in combined_summary.values()]
        print(f"Average HV={np.mean(avg_hv):.6f} ± {np.std(avg_hv):.6f}")
        print(f"Average Feasible Ratio={np.mean(avg_feas):.4f} ± {np.std(avg_feas):.4f}")
        
        return algo, all_fronts, combined_summary
    else:
        format_summary(scenario_name, all_summaries[0])
        return algo, all_fronts, all_summaries[0]

# ============================================================
# 15. Baseline Comparison (fair HV)
#    P0-4 calibration: all HV reference points are prior-based (algorithm-independent)
# ============================================================

def run_baseline_comparison(configs: List[RegionConfig], max_generations: int = 60, pop_size: int = 80, repeats: int = 5):
    print("\n" + "=" * 100)
    print("Baseline Comparison (Prior-Based HV Reference Points, Algorithm-Independent)")
    print("=" * 100)

    algo_defs = {
        "PFDM-CMOEA": lambda cfg: PFDM_CMOEA_PlusPlus(cfg, pop_size=pop_size, max_generations=max_generations, verbose=False),
        "IndependentEA": lambda cfg: IndependentEA(cfg, pop_size=pop_size, max_generations=max_generations, verbose=False),
        "GlobalSharingEA": lambda cfg: GlobalSharingEA(cfg, pop_size=pop_size, max_generations=max_generations, verbose=False),
        "CTAEA-Inspired": lambda cfg: CTAEAInspiredEA(cfg, pop_size=pop_size, max_generations=max_generations, verbose=False),
        "RVEA-Inspired": lambda cfg: RVEAInspiredEA(cfg, pop_size=pop_size, max_generations=max_generations, verbose=False),
        "NoReferenceNichingEA": lambda cfg: NoReferenceNichingEA(cfg, pop_size=pop_size, max_generations=max_generations, verbose=False),
    }

    all_repeat_stats = {}
    all_repeat_runtimes = {}

    for i in range(repeats):
        if repeats > 1:
            print(f"\n{'='*60}")
            print(f"Repeat {i+1}/{repeats}")
            print(f"{'='*60}")
        
        set_seed(42 + i)
        
        algos = {name: func(configs) for name, func in algo_defs.items()}
        all_fronts = {}
        runtimes = {}

        for name, algo in algos.items():
            start = time.time()
            algo.run()
            runtimes[name] = time.time() - start
            if hasattr(algo, "algo"):
                core = algo.algo
            else:
                core = algo
            all_fronts[name] = {rid: core.extract_population_nd_front(rid) for rid in core.region_ids}

        # P0-2: prior-based (algorithm-independent) reference points shared by all algorithms
        prior_ref_points = build_prior_reference_points(configs)
        norm_bounds = build_prior_normalization_bounds(configs)
        global_min = {rid: norm_bounds[rid][0] for rid in norm_bounds}
        global_max = {rid: norm_bounds[rid][1] for rid in norm_bounds}

        for name, algo in algos.items():
            # Pass prior reference points and bounds so all algorithms share one coordinate system
            summary = algo.summarize(ref_points=prior_ref_points, global_min=global_min, global_max=global_max) if hasattr(algo, "summarize") else algo.summarize(ref_points=prior_ref_points)
            hvs, feas = [], []
            for _, item in summary.items():
                hvs.append(item["hv"])
                feas.append(item["feasible_count"] / max(1, item["front_size"]))
            
            if name not in all_repeat_stats:
                all_repeat_stats[name] = {"hv": [], "feasible_ratio": [], "runtime": []}
            all_repeat_stats[name]["hv"].append(float(np.mean(hvs)) if hvs else 0.0)
            all_repeat_stats[name]["feasible_ratio"].append(float(np.mean(feas)) if feas else 0.0)
            all_repeat_stats[name]["runtime"].append(runtimes[name])

    # Compute mean and standard deviation
    print(f"\n{'='*100}")
    print(f"Baseline Comparison - Summary over {repeats} repeats")
    print(f"{'='*100}")
    print(f"{'Algorithm':<24} {'AvgHV':>12} {'±Std':>10} {'AvgFeasibleRatio':>20} {'±Std':>10} {'Runtime(s)':>14} {'±Std':>10}")
    print("-" * 100)
    
    final_stats = {}
    for name, stats in all_repeat_stats.items():
        hv_mean = float(np.mean(stats["hv"]))
        hv_std = float(np.std(stats["hv"]))
        feas_mean = float(np.mean(stats["feasible_ratio"]))
        feas_std = float(np.std(stats["feasible_ratio"]))
        runtime_mean = float(np.mean(stats["runtime"]))
        runtime_std = float(np.std(stats["runtime"]))
        
        final_stats[name] = {
            "avg_hv": hv_mean,
            "hv_std": hv_std,
            "avg_feasible_ratio": feas_mean,
            "feasible_ratio_std": feas_std,
            "runtime": runtime_mean,
            "runtime_std": runtime_std
        }
        
        print(f"{name:<24} {hv_mean:>12.6f} {hv_std:>10.6f} {feas_mean:>20.6f} {feas_std:>10.6f} {runtime_mean:>14.2f} {runtime_std:>10.2f}")

    return final_stats, prior_ref_points

# ============================================================
# 16. Ablation Study
#    P0-4 calibration: the "NoFederation" variant actually means "NoEliteTransfer"
# ============================================================

def run_ablation_study(configs: List[RegionConfig], max_generations: int = 60, repeats: int = 5):
    print("\n" + "=" * 100)
    print("Ablation Study")
    print("=" * 100)

    variant_defs = {
        "Full PFDM-CMOEA": lambda cfg: PFDM_CMOEA_PlusPlus(cfg, pop_size=80, max_generations=max_generations, verbose=False),
        # P0-4: NoFederation = NoEliteTransfer (cross-region elite transfer disabled)
        "NoFederation": lambda cfg: PFDM_CMOEA_PlusPlus(
            cfg, pop_size=80, max_generations=max_generations,
            base_federated_interval=10**9, elite_injection_ratio=0.0, similarity_threshold=2.0, verbose=False
        ),
        "NoReferenceNiching": lambda cfg: NoReferenceNichingEA(cfg, pop_size=80, max_generations=max_generations, verbose=False),
        "WeakMembrane": lambda cfg: PFDM_CMOEA_PlusPlus(
            cfg, pop_size=80, max_generations=max_generations,
            total_membrane_capacity=30, verbose=False
        ),
        "NoRepair": lambda cfg: PFDM_CMOEA_PlusPlus(
            cfg, pop_size=80, max_generations=max_generations,
            repair_prob=0.0, verbose=False
        ),
        "NoNearFeasibleBias": lambda cfg: PFDM_CMOEA_PlusPlus(
            cfg, pop_size=80, max_generations=max_generations,
            near_feasible_threshold_ratio=0.02, verbose=False
        ),
    }

    all_repeat_stats = {}

    for i in range(repeats):
        if repeats > 1:
            print(f"\n{'='*60}")
            print(f"Repeat {i+1}/{repeats}")
            print(f"{'='*60}")
        
        set_seed(42 + i)
        
        variants = {name: func(configs) for name, func in variant_defs.items()}
        raw_fronts = {}
        runtimes = {}
        
        for name, algo in variants.items():
            start = time.time()
            algo.run()
            runtimes[name] = time.time() - start
            if hasattr(algo, "algo"):
                core = algo.algo
            else:
                core = algo
            raw_fronts[name] = {rid: core.extract_population_nd_front(rid) for rid in core.region_ids}

        fair_ref_points = build_fair_reference_points(raw_fronts)

        for name, algo in variants.items():
            summary = algo.summarize(fair_ref_points) if hasattr(algo, "summarize") else algo.summarize(ref_points=fair_ref_points)
            hvs, feas = [], []
            for _, item in summary.items():
                hvs.append(item["hv"])
                feas.append(item["feasible_count"] / max(1, item["front_size"]))
            
            if name not in all_repeat_stats:
                all_repeat_stats[name] = {"hv": [], "feasible_ratio": [], "runtime": []}
            all_repeat_stats[name]["hv"].append(float(np.mean(hvs)) if hvs else 0.0)
            all_repeat_stats[name]["feasible_ratio"].append(float(np.mean(feas)) if feas else 0.0)
            all_repeat_stats[name]["runtime"].append(runtimes[name])

    # Compute mean and standard deviation
    print(f"\n{'='*100}")
    print(f"Ablation Study - Summary over {repeats} repeats")
    print(f"{'='*100}")
    print(f"{'Variant':<24} {'AvgHV':>12} {'±Std':>10} {'AvgFeasibleRatio':>18} {'±Std':>10} {'Runtime(s)':>14} {'±Std':>10}")
    print("-" * 100)
    
    final_stats = {}
    for name, stats in all_repeat_stats.items():
        hv_mean = float(np.mean(stats["hv"]))
        hv_std = float(np.std(stats["hv"]))
        feas_mean = float(np.mean(stats["feasible_ratio"]))
        feas_std = float(np.std(stats["feasible_ratio"]))
        runtime_mean = float(np.mean(stats["runtime"]))
        runtime_std = float(np.std(stats["runtime"]))
        
        final_stats[name] = {
            "avg_hv": hv_mean,
            "hv_std": hv_std,
            "avg_feasible_ratio": feas_mean,
            "feasible_ratio_std": feas_std,
            "runtime": runtime_mean,
            "runtime_std": runtime_std
        }
        
        print(f"{name:<24} {hv_mean:>12.6f} {hv_std:>10.6f} {feas_mean:>18.6f} {feas_std:>10.6f} {runtime_mean:>14.2f} {runtime_std:>10.2f}")

    return final_stats

# ============================================================
# 17. Multi-Scenario Benchmark
# ============================================================

def run_full_benchmark(pop_size: int = 80, max_generations: int = 50, selected_scenarios: Optional[List[str]] = None, repeats: int = 5):
    scenarios = ScenarioFactory.all_scenarios()
    if selected_scenarios is not None:
        scenarios = {k: v for k, v in scenarios.items() if k in selected_scenarios}

    outputs = {}

    for name, configs in scenarios.items():
        print("\n" + "#" * 100)
        print(f"Running scenario: {name}")
        print("#" * 100)
        stats, fair_ref = run_baseline_comparison(configs, max_generations=max_generations, pop_size=pop_size, repeats=repeats)
        outputs[name] = {
            "stats": stats,
            "fair_ref_points": fair_ref
        }

    return outputs

# ============================================================
# 18. Main
# ============================================================

if __name__ == "__main__":
    set_seed(42)

    print("""
    ╔══════════════════════════════════════════════════════════════════════════════════════╗
    ║                           PFDM-CMOEA Upgraded Edition                             ║
    ║   Dual-Membrane Constrained MOEA with SG-ET (Similarity-Gated Elite Transfer)      ║
    ║   Terminology (P0-4): the cross-region mechanism is island-model elite transfer, not FL   ║
    ╚══════════════════════════════════════════════════════════════════════════════════════╝
    """)

    # # 1) Medium scenario test
    # configs_medium = ScenarioFactory.medium()
    # algo, fronts, summary = run_single_scenario(
    #     scenario_name="medium",
    #     configs=configs_medium,
    #     pop_size=80,
    #     max_generations=50,
    #     verbose=True,
    #     repeats=5
    # )

    # # 2) High-heterogeneity scenario test
    # configs_high_het = ScenarioFactory.high_heterogeneity()
    # algo_het, fronts_het, summary_het = run_single_scenario(
    #     scenario_name="high_heterogeneity",
    #     configs=configs_high_het,
    #     pop_size=80,
    #     max_generations=60,
    #     verbose=True,
    #     repeats=5
    # )

    # # 3) Medium fair baseline comparison
    # medium_baseline_stats, _ = run_baseline_comparison(configs_medium, max_generations=40, pop_size=80, repeats=5)

    # # 4) High-heterogeneity baseline comparison
    # het_baseline_stats, _ = run_baseline_comparison(configs_high_het, max_generations=50, pop_size=80, repeats=5)

    # # 5) Medium ablation study
    # medium_ablation_stats = run_ablation_study(configs_medium, max_generations=40, repeats=5)

    # # 6) High-heterogeneity ablation study
    # het_ablation_stats = run_ablation_study(configs_high_het, max_generations=50, repeats=5)

    # 7) Generate the experiment report
    print("\n" + "=" * 100)
    print("Generating experiment report...")
    print("=" * 100)
    
    # Import the report-generation module
    import sys
    import os
    sys.path.append(os.path.dirname(os.path.abspath(__file__)))
    from generate_report import save_results
    
    # Build the experiment-results data structure
    experiment_results = {
        "medium": {
            "average": {
                "hv_mean": summary.get('avg_hv', 0),
                "hv_std": summary.get('avg_hv_std', 0),
                "feasible_ratio_mean": summary.get('avg_feasible_ratio', 0),
                "feasible_ratio_std": summary.get('avg_feasible_ratio_std', 0)
            },
            "regions": {}
        },
        "high_heterogeneity": {
            "average": {
                "hv_mean": summary_het.get('avg_hv', 0),
                "hv_std": summary_het.get('avg_hv_std', 0),
                "feasible_ratio_mean": summary_het.get('avg_feasible_ratio', 0),
                "feasible_ratio_std": summary_het.get('avg_feasible_ratio_std', 0)
            },
            "regions": {}
        }
    }
    
    # Process medium-scenario regional data
    if hasattr(summary, 'keys'):
        for rid in summary:
            if isinstance(rid, str) and rid.isdigit():
                region_data = summary[rid]
                experiment_results["medium"]["regions"][rid] = {
                    "hv_mean": region_data.get('hv_mean', 0),
                    "hv_std": region_data.get('hv_std', 0),
                    "delay_mean": region_data.get('delay_mean', 0),
                    "delay_std": region_data.get('delay_std', 0),
                    "energy_mean": region_data.get('energy_mean', 0),
                    "energy_std": region_data.get('energy_std', 0),
                    "risk_mean": region_data.get('risk_mean', 0),
                    "risk_std": region_data.get('risk_std', 0),
                    "front_size": region_data.get('front_size', 0)
                }
    
    # Process high_heterogeneity regional data
    if hasattr(summary_het, 'keys'):
        for rid in summary_het:
            if isinstance(rid, str) and rid.isdigit():
                region_data = summary_het[rid]
                experiment_results["high_heterogeneity"]["regions"][rid] = {
                    "hv_mean": region_data.get('hv_mean', 0),
                    "hv_std": region_data.get('hv_std', 0),
                    "delay_mean": region_data.get('delay_mean', 0),
                    "delay_std": region_data.get('delay_std', 0),
                    "energy_mean": region_data.get('energy_mean', 0),
                    "energy_std": region_data.get('energy_std', 0),
                    "risk_mean": region_data.get('risk_mean', 0),
                    "risk_std": region_data.get('risk_std', 0),
                    "front_size": region_data.get('front_size', 0)
                }
    
    # Process baseline-comparison data
    if medium_baseline_stats:
        experiment_results["medium"]["baselines"] = medium_baseline_stats
    if het_baseline_stats:
        experiment_results["high_heterogeneity"]["baselines"] = het_baseline_stats
    
    # Save experiment results
    save_results(experiment_results, None)

    # 8) Comprehensive multi-scenario benchmark (enable as needed)
    # run_full_benchmark(
    #     pop_size=80,
    #     max_generations=40,
    #     repeats=5,
    #     selected_scenarios=[
    #         "medium",
    #         "high_heterogeneity",
    #         "sparse_feasible",
    #         "multi_bottleneck_extreme",
    #         "cross_region_imbalance"
    #     ]
    # )
