#!/usr/bin/env python3
"""Native/foreign state validation plus ideal arithmetic checks for new cases."""
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'integration/baselines'))
from c2_to_earth import emit_plan
import c2_reference as c2


def main():
    folder = ROOT / 'results/asymmetric-2026-10-31'
    engine = c2.Engine(ROOT / 'build-release/farkfhe-c2')
    base = json.loads((folder / 'farkfhe/report.json').read_text())['rows']
    portfolio = {r['name']: r for r in json.loads((folder / 'portfolio/report.json').read_text())['rows']}
    widefile = folder / 'core32/report.json'
    wide = {r['name']: r for r in json.loads(widefile.read_text())['rows']} if widefile.exists() else {}
    rows = []
    for source in json.loads((folder / 'shared/imports.json').read_text())['rows']:
        name = source['name']
        document = json.loads((folder / f'shared/{name}.json').read_text())
        instance = c2.Instance.from_dict(json.loads((folder / f'shared/{name}.c2.json').read_text()))
        choices = []
        p = portfolio.get(name)
        if p and len(p['heuristics']) == 3:
            mode, best = min(p['heuristics'].items(), key=lambda item: (item[1]['cost']['total_cost'], item[1]['wall_seconds']))
            answer = json.loads(Path(best['report']).read_text())
            choices.append(('core12', answer['schedule'], {**best, 'selection': mode, 'seed_seconds': p['seed_seconds']}))
        if name in wide:
            answer = json.loads(Path(wide[name]['report']).read_text())
            choices.append(('core32', answer['schedule'], wide[name]))
        original = next((r for r in base if r['name'] == name), {})
        reference = original.get('reference', {})
        if reference.get('schedule') is not None:
            choices.append(('global', reference['schedule'], {key: reference.get(key) for key in
                ['runtime_seconds', 'status', 'certified_optimal', 'best_bound', 'incumbent_objective']}))
        for kind, schedule, metadata in choices:
            checked = engine.evaluate(instance, schedule)
            if not checked['feasible']:
                raise ValueError('native management validation failed')
            text, preparation = emit_plan(document, schedule, checked)
            path = folder / f'c2-{name}-{kind}.mlir'
            path.write_text(text)
            report = folder / f'c2-{name}-{kind}.json'
            command = [str(ROOT / '.venv-baselines/bin/python'), str(ROOT / 'integration/baselines/evaluate_earth.py'),
                str(path), str(folder / 'shared/management-profile.json'), str(report),
                '--source-json', str(folder / f'shared/{name}.json')]
            process = subprocess.run(command, capture_output=True, text=True,
                env={**os.environ, 'MPLCONFIGDIR': '/tmp/farkfhe-matplotlib'}, timeout=60)
            if process.returncode:
                raise ValueError(process.stderr)
            validated = json.loads(report.read_text())
            if validated['ideal_arithmetic_check']['status'] != 'passed':
                raise ValueError('ideal arithmetic spot check failed')
            if validated['management_cost'] != checked['cost']['total_cost'] + preparation:
                raise ValueError('common management price mismatch')
            rows.append({'name': name, 'kind': kind, 'metadata': metadata,
                'c2_objective': checked['cost']['total_cost'], 'bootstrap_preparation_rescales': preparation,
                'instance_sha256': instance.digest(), 'command': command, **validated})
            print(name, kind, checked['cost']['total_cost'], validated['management_cost'], flush=True)
    (folder / 'c2-comparison.json').write_text(json.dumps({'rows': rows}, indent=2) + '\n')


if __name__ == '__main__':
    main()
