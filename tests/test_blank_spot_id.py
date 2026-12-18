"""Blank or whitespace-only spot_id must fail every manifest gate. SYNTHETIC fixtures."""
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
import evsweep  # noqa: E402
import extract_pack  # noqa: E402
import extract_pack_v2  # noqa: E402
import synthetic  # noqa: E402
import verify_tier  # noqa: E402


def quiet(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = fn(*a, **k)
    return rc, buf.getvalue()


class BlankSpotIdTests(unittest.TestCase):
    def test_blank_or_whitespace_spot_id_rejected_everywhere(self):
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
            for i, val in enumerate(("", "   ")):
                m = copy.deepcopy(man)
                m["spots"][0]["spot"]["spot_id"] = val
                with open(man_path, "w") as f:
                    json.dump(m, f)
                self.assertEqual(verify_tier.load_manifest(batch), (None, "manifest spot entry has an empty spot_id"))
                self.assertEqual(evsweep.load_manifest(batch), (None, "manifest spot entry has an empty spot_id"))
                self.assertEqual(extract_pack_v2._manifest_spots(m), (None, "manifest spot entry has an empty spot_id"))
                out = os.path.join(t, "pack%d.json" % i)
                rc, log = quiet(extract_pack.run, batch, out, out + ".rej", allow_synthetic=True)
                self.assertEqual(rc, 1, log)
                self.assertIn("empty spot_id", log)
                self.assertFalse(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
