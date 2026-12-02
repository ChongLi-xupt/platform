import itertools
import random
import sys
import unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from edge_fml.model import Region, Tasks, Solution, Evaluator, generate_scenario, snapshot
from edge_fml.evolution import adapt, hypervolume, nondominated, LocalOptimizer
from edge_fml.federation import split_secret, recover_secret, aggregate_summaries, clusters_for, PRIME

class PortTests(unittest.TestCase):
    def fixture(self):
        r=Region(1,1,10,2,8,10,.2)
        t=Tasks(np.array([1.,2.]),np.array([1e9,2e9]),np.array([10.,10.]),np.array([2,4]),np.ones(2),np.ones(2))
        s=Solution(np.array([1,0]),np.array([1,0]),np.array([.5,.4]),np.array([2,1]),1)
        return r,t,s

    def test_evaluator_against_hand_calculated_fixture(self):
        r,t,s=self.fixture();Evaluator(r,t).evaluate(s)
        np.testing.assert_allclose(s.objectives,[13.24,.536,.75],atol=1e-12)
        self.assertEqual(s.cv,0)

    def test_native_model_limits_are_explicit(self):
        r,t,s=self.fixture();ev=Evaluator(r,t);ev.evaluate(s);old=s.objectives.copy()
        s.cache[:]=0;ev.evaluate(s);np.testing.assert_array_equal(s.objectives,old)
        t.deadline_s[1]=.001;ev.evaluate(s);self.assertEqual(s.cv,0) # native ignores local deadline
        t.deadline_s[0]=.001;ev.evaluate(s);self.assertGreater(s.violations[2],0)
        s.security[0]=1;ev.evaluate(s);self.assertEqual(s.violations[3],1)

    def test_shape_domain_validation(self):
        r,t,s=self.fixture();s.resource[0]=float('nan')
        with self.assertRaises(ValueError):Evaluator(r,t).evaluate(s)

    def test_adaptation_preserves_dimensions_and_rechecks(self):
        r,t,s=self.fixture();Evaluator(r,t).evaluate(s)
        target=Region(2,2,1,5,80,15,.5)
        result=adapt(s,r,target,t)
        self.assertIsNotNone(result);self.assertEqual(len(result.offload),5)
        self.assertEqual(result.source,2);self.assertLessEqual(result.cv,1e-8)
        self.assertLessEqual(np.dot(result.cache,t.data_mb),1)
        t.deadline_s[:]=1e-8
        self.assertIsNone(adapt(s,r,target,t))

    def test_integer_sharing_threshold_subsets_and_large_field_values(self):
        values=[PRIME-2,2**54+123,0,142]
        shares=split_secret(values,5,3,random.Random(9))
        for subset in itertools.combinations(shares,3):self.assertEqual(recover_secret(subset,3),values)
        with self.assertRaises(ValueError):recover_secret(shares[:2],3)
        with self.assertRaises(ValueError):recover_secret([shares[0]]*3,3)

    def test_aggregate_is_sum_then_mean_with_bounded_quantization(self):
        rows=[[.01,1.23456789,0,.02],[1,2,3,4]]
        mean,meta=aggregate_summaries(rows,[.2,.8],random.Random(3))
        np.testing.assert_allclose(mean,np.mean(rows,axis=0),atol=5e-7)
        self.assertEqual(meta['participants'],2)

    def test_cluster_edge_cases_and_partition(self):
        regions,_=generate_scenario(6,'heterogeneous',123)
        a,_=clusters_for(regions,np.random.default_rng(4))
        b,_=clusters_for(regions,np.random.default_rng(4))
        self.assertEqual(a,b);self.assertEqual(sorted(i for g in a for i in g),list(range(6)))
        same=[regions[0]]*4
        self.assertEqual(clusters_for(same,np.random.default_rng(1))[0],[[0,1,2,3]])
        self.assertEqual(clusters_for(regions[:2],np.random.default_rng(1))[0],[[0],[1]])

    def test_hypervolume_known_union_without_small_front_guard(self):
        self.assertEqual(hypervolume([], [3,3,3]),0)
        self.assertEqual(hypervolume([[1,1,1]],[3,3,3]),8)
        self.assertEqual(hypervolume([[1,2,1],[2,1,1]],[3,3,3]),6)
        self.assertEqual(hypervolume([[1,1,1],[2,2,2],[1,1,1]],[3,3,3]),8)

    def test_local_run_outputs_finite_and_feasible_archive(self):
        rs,ts=generate_scenario(2,'moderate',123)
        o=LocalOptimizer(rs[0],ts[0],10,np.random.default_rng(42));o.evolve(2)
        self.assertEqual(len(o.population),10)
        self.assertTrue(all(np.isfinite(s.objectives).all() for s in o.population))
        self.assertTrue(all(s.cv<=1e-8 for s in o.archive))

if __name__=='__main__':unittest.main()
