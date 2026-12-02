"""Execute the archived PFDM experiment scripts in a fresh output directory."""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from common import ROOT

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    scripts = {
        'comparison': 'run_full_comparison.py',
        'ablation': 'run_full_ablation.py',
    }
    parser.add_argument('suite', choices=scripts)
    parser.add_argument('output', type=Path, help='New directory for scripts and generated results')
    args = parser.parse_args()
    output = args.output.resolve()
    shutil.copytree(ROOT / 'research' / 'pfdm', output)
    environment = {**os.environ, 'MPLBACKEND': 'Agg', 'PYTHONUNBUFFERED': '1',
                   'MPLCONFIGDIR': str(output / '.matplotlib')}
    script = output / 'experiments' / scripts[args.suite]
    subprocess.run([sys.executable, str(script)], cwd=output, env=environment, check=True)
    if args.suite == 'comparison':
        for scenario in ('medium', 'high_heterogeneity', 'deadline_tight', 'security_sensitive'):
            path = output / 'results' / 'comparison' / f'{scenario}_results.json'
            data = json.loads(path.read_text(encoding='utf-8'))
            if len(data) != 6 or any(len(runs) != 10 for runs in data.values()):
                raise RuntimeError(f'Incomplete comparison results: {path}')
    else:
        for scenario in ('medium', 'high_heterogeneity', 'deadline_tight', 'security_sensitive'):
            path = output / 'ablation_results' / f'ablation_{scenario}_200gen_10rep.json'
            if not path.is_file():
                raise RuntimeError(f'Missing ablation results: {path}')

if __name__ == '__main__':
    main()
