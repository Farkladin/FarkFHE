#!/usr/bin/env python3
"""Cross-check local/global C2 results in the external Earth state checker."""
import json
from pathlib import Path
import subprocess
import sys
import os
import argparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'integration/baselines'))
from c2_to_earth import emit_plan
import c2_reference as c2


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--portfolio', action='store_true')
    parser.add_argument('--folder', type=Path, default=ROOT / 'results/baselines-2026-10-31')
    parser.add_argument('--check-arithmetic', action='store_true')
    args = parser.parse_args()
    folder = args.folder.resolve()
    base = json.loads((folder / 'farkfhe/report.json').read_text())
    prefix = 'farkfhe-portfolio' if args.portfolio else 'farkfhe'
    portfolio = {row['name']: row for row in json.loads((folder / 'portfolio/report.json').read_text())['rows']} if args.portfolio else {}
    engine = c2.Engine(ROOT / 'build-release/farkfhe-c2')
    rows = []
    for row in base['rows']:
        if row.get('status') != 'completed':
            continue
        name = row['name']
        if args.portfolio:
            row = {**row, **portfolio[name]}
        document = json.loads((folder / f'shared/{name}.json').read_text())
        instance = c2.Instance.from_dict(json.loads((folder / f'shared/{name}.c2.json').read_text()))
        mode, best = min(((mode, row['heuristics'][mode]) for mode in ['candidate', 'window', 'hybrid']),
                         key=lambda pair: (pair[1]['cost']['total_cost'], pair[1]['wall_seconds']))
        local = json.loads(Path(best['report']).read_text())
        options = [('local', local['schedule']), ('global', row['reference']['schedule'])]
        for kind, schedule in options:
            if schedule is None:
                continue
            native = engine.evaluate(instance, schedule)
            if not native['feasible']:
                raise ValueError('C2 native validation failed')
            text, extra = emit_plan(document, schedule, native)
            path = folder / f'{prefix}-{name}-{kind}.mlir'
            path.write_text(text)
            output = folder / f'{prefix}-{name}-{kind}.validated.json'
            command = [str(ROOT / '.venv-baselines/bin/python'), str(ROOT / 'integration/baselines/evaluate_earth.py'),
                       str(path), str(folder / 'shared/management-profile.json'), str(output)]
            if args.check_arithmetic:
                command += ['--source-json', str(folder / f'shared/{name}.json')]
            result = subprocess.run(command, capture_output=True, text=True,
                                    env={**os.environ, 'MPLCONFIGDIR': '/tmp/farkfhe-matplotlib'})
            entry = {'name': name, 'kind': kind, 'c2_objective': native['cost']['total_cost'],
                     'bootstrap_preparation_rescales': extra, 'command': command}
            if result.returncode:
                entry.update(status='external_state_validation_failed', diagnostic=result.stderr)
            else:
                entry.update(json.loads(output.read_text()))
                if entry['management_cost'] != entry['c2_objective'] + extra:
                    raise ValueError('external management cost mismatch')
            if kind == 'local':
                entry.update(selection=mode, local_seconds=best['wall_seconds'], statistics=best['statistics'], seed_seconds=row['seed_seconds'])
            else:
                entry.update(ilp_seconds=row['reference']['runtime_seconds'], ilp_status=row['reference']['status'],
                             certified_c2_optimal=row['reference']['certified_optimal'], c2_bound=row['reference']['best_bound'])
            rows.append(entry)
            print(name, kind, entry['status'], entry.get('management_cost'), flush=True)
    (folder / f'{prefix}-comparison.json').write_text(json.dumps({'rows': rows}, indent=2) + '\n')


if __name__ == '__main__':
    main()
