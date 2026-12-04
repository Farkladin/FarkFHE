#!/usr/bin/env python3
"""Contracts needed to compare complete published packed DAGs."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
from prepare_c3_large import load_source, rotation_steps


class LargeImportTests(unittest.TestCase):
    def test_rotation_expansion_preserves_permutation_for_every_offset(self):
        allowed = {sign*(1 << k) for sign in (-1, 1) for k in range(13)} | {8192}
        for offset in range(-16384, 16385):
            steps = rotation_steps(offset)
            self.assertEqual(sum(steps) % 16384, offset % 16384)
            self.assertTrue(set(steps) <= allowed)
        self.assertEqual(rotation_steps(16384), [])

    def source(self, body):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'fixture.mlir'
            path.write_text(body)
            return load_source(path)

    def test_repeated_operand_and_output_survive_import(self):
        graph = self.source('''%0 = "earth.mul"(%arg0, %arg0) : () -> ()
%1 = "earth.rescale"(%0) : () -> ()
"func.return"(%1) : () -> ()
''')
        self.assertEqual(graph['nodes'][1]['operands'], [0, 0])
        self.assertEqual(graph['outputs'], [1])
        self.assertEqual(graph['stripped_management'], {'rescale': 1})

    def test_unknown_operations_and_batched_ciphertexts_fail_closed(self):
        for line in ['%0 = "earth.unsupported"(%arg0) : () -> ()',
                     '%0 = "earth.negate"(%arg0) : () -> tensor<2x!earth.ct>']:
            with self.assertRaises(ValueError):
                self.source(line+'\n"func.return"(%0) : () -> ()\n')


if __name__ == '__main__':
    unittest.main()
