"""Shared evaluation for the two Python algorithm adapters."""
import numpy as np

from edge_fml.evolution import hypervolume

HV_POLICY = 'exact 3D minimization HV; normalized by prior reference box from zero'
FRONT_POLICY = 'finite feasible nondominated points from final regional population'


def evaluate_region(population_size, feasible_count, objectives, reference):
    reference = np.asarray(reference, dtype=float)
    if reference.shape != (3,) or not np.isfinite(reference).all() or (reference <= 0).any():
        raise ValueError('Expected three strictly positive reference coordinates')
    points = np.asarray(objectives, dtype=float).reshape(-1, 3)
    normalized = points / reference
    return {
        'population_size': population_size,
        'feasible_ratio': feasible_count / population_size if population_size else 0.0,
        'hv': hypervolume(normalized, np.ones(3)),
    }
