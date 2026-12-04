#!/usr/bin/env python3
"""Compile physical measurements into a fingerprinted integer lookup table."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from c3_profile import compile_raw

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('raw', type=Path); p.add_argument('output', type=Path)
    p.add_argument('--tick-ns', type=int, default=1000)
    p.add_argument('--provenance', type=Path, required=True, help='Frozen before the physical run')
    a = p.parse_args()
    context = json.loads(a.provenance.read_text())
    raw = json.loads(a.raw.read_text())
    doc = compile_raw(raw, context, tick_ns=a.tick_ns)
    doc['measurement']['completed_at_utc'] = datetime.fromtimestamp(a.raw.stat().st_mtime, timezone.utc).isoformat()
    doc['measurement']['raw_file_sha256'] = hashlib.sha256(a.raw.read_bytes()).hexdigest()
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(doc, indent=2, allow_nan=False)+'\n')
    print(doc['profile_id'], len(doc['cells']), doc['context']['hardware'])


if __name__ == '__main__':
    main()
