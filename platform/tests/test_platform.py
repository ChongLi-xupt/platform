import copy
import json
import sys
import unittest
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import comparison_key, recommend, validate_config, validate_result, dump, read

class ContractTests(unittest.TestCase):
    def test_concurrent_status_reads_and_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'job.json';dump(path,{'value':0})
            def writer():
                for i in range(50):dump(path,{'value':i})
            def reader():
                for _ in range(100):self.assertIsInstance(read(path)['value'],int)
            with ThreadPoolExecutor(max_workers=4) as pool:
                futures=[pool.submit(writer)]+[pool.submit(reader) for _ in range(3)]
                for f in futures:f.result()

    def test_config_rejects_invalid_and_cross_model(self):
        for c in [{'seed': True}, {'population': 1}, {'generations': 0}, {'algorithm':'x'},
                  {'algorithm':'Edge-FML','scenario':'deadline_tight'}, {'arbitrary_code':'x'}]:
            with self.assertRaises(ValueError): validate_config(c)

    def test_choice_uses_only_feasible_and_respects_weights(self):
        s = [dict(id='a', feasible=True, objectives=[1,10,5]), dict(id='b', feasible=True, objectives=[10,1,1]),
             dict(id='bad', feasible=False, objectives=[0,0,0])]
        self.assertEqual(recommend(s,[1,0,0])['solution']['id'], 'a')
        self.assertEqual(recommend(s,[0,1,0])['solution']['id'], 'b')
        self.assertIsNone(recommend([], [1,1,1]))
        with self.assertRaises(ValueError): recommend(s, [0,0,0])
        with self.assertRaises(ValueError): recommend(s, [float('nan'),1,1])

    def test_import_and_compare_reject_mismatched_provenance(self):
        with self.assertRaises(ValueError): validate_result({'HV': .99})
        meta = dict(model_id='a', scenario_hash='x', objectives=[dict(name='f',unit='u')]*3, reference_points=[1,2,3], hv_policy='p', algorithm_version='commit')
        a = dict(schema_version=1, algorithm='PFDM-CMOEA',metadata=meta,regions=[])
        validate_result(a)
        for key in ['model_id','scenario_hash','reference_points','hv_policy']:
            b=copy.deepcopy(a); b['metadata'][key]='other'
            self.assertNotEqual(comparison_key(a),comparison_key(b))

if __name__ == '__main__': unittest.main()
