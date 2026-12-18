"""Optional manifest list_id contract: absent/valid accepted, blank/non-string rejected by every gate. SYNTHETIC fixtures."""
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


class ListIdContractTests(unittest.TestCase):
    def test_list_id_shapes_agree_across_gates(self):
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
            cases = [("absent", None, 0), ("valid", "syn-list-1", 0), ("blank", "", 1), ("nonstr", 123, 1),
                     ("space", "   ", 1)]
            for name, val, want in cases:
                m = copy.deepcopy(man)
                if val is None:
                    m.pop("list_id", None)
                else:
                    m["list_id"] = val
                with open(man_path, "w") as f:
                    json.dump(m, f)
                out1 = os.path.join(t, "v1_%s.json" % name)
                rc1, log1 = quiet(extract_pack.run, batch, out1, out1 + ".rej", allow_synthetic=True)
                out2 = os.path.join(t, "v2_%s.json" % name)
                rc2, log2 = quiet(extract_pack_v2.main, ["texassolver", batch, "--out", out2, "--allow-synthetic"])
                rc3, log3 = quiet(verify_tier.main, [batch, "--allow-synthetic"])
                rc4, log4 = quiet(evsweep.main, [batch, "--allow-synthetic"])
                self.assertEqual((rc1, rc2, rc3, rc4), (want,) * 4,
                                 "%s: v1=%r v2=%r tier=%r sweep=%r" % (name, log1[-200:], log2[-200:],
                                                                       log3[-200:], log4[-200:]))
                if want:
                    for log in (log3, log4):
                        self.assertIn("manifest list_id must be a non-empty string", log)
                    self.assertEqual(verify_tier.load_manifest(batch),
                                     (None, "manifest list_id must be a non-empty string"))
                    self.assertEqual(evsweep.load_manifest(batch),
                                     (None, "manifest list_id must be a non-empty string"))


if __name__ == "__main__":
    unittest.main()
