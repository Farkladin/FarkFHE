#!/usr/bin/env python3
"""Scientific figure of same-seed C2 local-search quality; no external objectives."""
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import FuncNorm
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'results/all-methods-2026-11-02'


def main():
    report = json.loads((BASE / 'report.json').read_text())
    methods = [m['name'] for m in report['methods'] if m['kind'] == 'local']
    cases = [c['name'] for c in report['cases']]
    rows = {(r['case'], r['method']): r for r in report['rows']}
    costs = np.array([[rows[c, m]['c2_cost'] for c in cases] for m in methods], dtype=float)
    regret = 100 * (costs / costs.min(axis=0) - 1)
    fig, ax = plt.subplots(figsize=(11, 9))
    norm = FuncNorm((np.log1p, np.expm1), vmin=0, vmax=float(regret.max()))
    im = ax.imshow(regret, cmap='YlOrRd', norm=norm, aspect='auto')
    ax.set_xticks(range(len(cases)), ['Matrix 2x2\n72 nodes', 'Closed\n138 nodes',
                                    'Braided\n138 nodes', 'MNIST\n1,133 nodes', 'Braided\n99,996 nodes'])
    ax.set_yticks(range(len(methods)), methods)
    ax.tick_params(axis='both', length=0, pad=8)
    for y in range(len(methods)):
        for x in range(len(cases)):
            value = regret[y, x]
            ax.text(x, y, f'{value:.2f}', ha='center', va='center', fontsize=10,
                    fontweight='bold' if value == 0 else 'normal',
                    color='white' if norm(value) > 0.66 else '#18202a')
    ax.set_xticks(np.arange(-.5, len(cases), 1), minor=True)
    ax.set_yticks(np.arange(-.5, len(methods), 1), minor=True)
    ax.grid(which='minor', color='white', linewidth=1)
    ax.tick_params(which='minor', bottom=False, left=False)
    cbar = fig.colorbar(im, ax=ax, shrink=.78, pad=.035)
    cbar.set_label('Excess cost vs best observed local result (%)\nLogarithmic color scale')
    ticks = [0, 1, 10, 100, 400]
    cbar.set_ticks([x for x in ticks if x <= regret.max()])
    cbar.set_ticklabels([str(x) for x in ticks if x <= regret.max()])
    fig.suptitle('C2 local-search quality across graph structures', fontsize=16, x=.52, y=.985)
    ax.set_title('Same seed per case; 10 s process deadline; one solver thread; one observation',
                 fontsize=10, pad=17)
    fig.text(.02, .014, '0 = best observed among these local runs (not necessarily global optimum). '
             'Whole K-path candidates on 99,996 nodes exceeded the halo cap.', fontsize=9)
    fig.tight_layout(rect=(0, .035, 1, .97))
    path = BASE / 'local-quality.png'
    fig.savefig(path, dpi=180)
    fig.savefig(BASE / 'local-quality.pdf')
    print(path)


if __name__ == '__main__':
    main()
