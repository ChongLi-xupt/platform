"""Run the archived paper protocol and audit each completed scenario."""
import json
import re
import subprocess
import sys
import threading
from datetime import datetime

from common import ROOT, read

SCENARIOS = ('medium', 'high_heterogeneity', 'deadline_tight', 'security_sensitive')
BATCH_ID = re.compile(r'pfdm-paper-comparison-[0-9]{8}-[0-9]{6}(?:-[0-9]{6})?')
LOCK = threading.Lock()
ACTIVE = set()


def compare_runs(actual, expected):
    # Compare archived metrics at their original algorithm, repeat and region keys.
    return [
        {
            'algorithm': algorithm,
            'matching_runs': sum(
                json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)
                for left, right in zip(actual.get(algorithm, []), runs)
            ),
            'expected_runs': len(runs),
            'actual_runs': len(actual.get(algorithm, [])),
        }
        for algorithm, runs in expected.items()
    ]


def batches(root):
    return [status(root, log.stem) for log in sorted(root.glob('pfdm-paper-comparison-*.log'), reverse=True)
            if BATCH_ID.fullmatch(log.stem)]


def status(root, batch_id):
    if not BATCH_ID.fullmatch(batch_id):
        raise ValueError('无效的对比批次编号')
    log = root / (batch_id + '.log')
    if not log.is_file():
        raise FileNotFoundError(batch_id)
    exit_path = root / (batch_id + '.exit')
    marker = root / (batch_id + '.web')
    state = 'running'
    if exit_path.is_file():
        state = 'succeeded' if exit_path.read_text().strip() == '0' else 'failed'
    elif marker.exists() and batch_id not in ACTIVE:
        state = 'interrupted'
    reports = []
    for scenario in SCENARIOS:
        filename = scenario + '_results.json'
        path = root / batch_id / 'results' / 'comparison' / filename
        if not path.is_file():
            continue
        try:
            actual = read(path)
        except json.JSONDecodeError:  # Upstream is still writing this scenario.
            continue
        reference = read(ROOT / 'web' / 'original' / 'results' / 'comparison' / filename)
        reports.append({'scenario': scenario, 'algorithms': compare_runs(actual, reference)})
    with log.open('rb') as stream:
        stream.seek(max(0, log.stat().st_size - 5000))
        tail = stream.read().decode('utf-8', errors='replace')
    return {'id': batch_id, 'status': state, 'scenarios': reports, 'log': tail}


def start(root):
    with LOCK:
        if any(batch['status'] == 'running' for batch in batches(root)):
            raise ValueError('已有完整对比批次在运行')
        batch_id = 'pfdm-paper-comparison-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        log = root / (batch_id + '.log')
        (root / (batch_id + '.web')).touch()
        with log.open('wb') as stream:
            process = subprocess.Popen(
                [sys.executable, '-u', str(ROOT / 'run_research.py'), 'comparison', str(root / batch_id)],
                cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT,
            )
        ACTIVE.add(batch_id)

        def finish():
            code = process.wait()
            target = root / (batch_id + '.exit')
            temp = target.with_suffix('.tmp')
            temp.write_text(str(code), encoding='ascii')
            temp.replace(target)
            ACTIVE.discard(batch_id)

        threading.Thread(target=finish, daemon=True).start()
        return status(root, batch_id)
