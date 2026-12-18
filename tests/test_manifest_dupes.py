"""Duplicate spot_id in a v1 manifest must be rejected before extraction. SYNTHETIC fixtures."""
import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import batch_generate  # noqa: E402
import extract_pack  # noqa: E402
import synthetic  # noqa: E402


def quiet(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = fn(*a, **k)
    return rc, buf.getvalue()


class ManifestDuplicateIdTests(unittest.TestCase):
    def test_duplicate_spot_id_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            batch = os.path.join(t, "batch")
            sl = os.path.join(t, "list.json")
            with open(sl, "w") as f:
                json.dump(synthetic.SPOT_LIST, f)
            self.assertEqual(quiet(batch_generate.main, [sl, "--out", batch])[0], 0)
            synthetic.write_spot_outputs(batch, "synthetic-river-1", synthetic.synthetic_output())
            man_path = os.path.join(batch, "manifest.json")
            with open(man_path) as f:
                man = json.load(f)
            dup = copy.deepcopy(man)
            dup["spots"].append(copy.deepcopy(dup["spots"][0]))
            with open(man_path, "w") as f:
                json.dump(dup, f)
            out = os.path.join(t, "pack.json")
            rc, log = quiet(extract_pack.run, batch, out, out + ".rej", allow_synthetic=True)
            self.assertEqual(rc, 1, log)
            self.assertIn("duplicate spot_id", log)
            self.assertFalse(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
