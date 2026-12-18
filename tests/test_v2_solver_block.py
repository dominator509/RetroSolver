"""v2 TexasSolver entry point: solver name/version must be non-empty strings, checked before extraction. SYNTHETIC fixtures."""
import contextlib
import copy
import io
import json
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import batch_generate  # noqa: E402
import extract_pack_v2  # noqa: E402
import synthetic  # noqa: E402

MSG = "manifest solver object needs non-empty string name and version"


def quiet(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = fn(*a, **k)
    return rc, buf.getvalue()


class V2SolverBlockTests(unittest.TestCase):
    def test_solver_metadata_validated_before_extraction(self):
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
            bad_cases = [
                ("missing_name", lambda s: s.pop("name", None)),
                ("missing_version", lambda s: s.pop("version", None)),
                ("blank_name", lambda s: s.__setitem__("name", "")),
                ("whitespace_version", lambda s: s.__setitem__("version", "   ")),
                ("nonstr_name", lambda s: s.__setitem__("name", 123)),
                ("nonstr_version", lambda s: s.__setitem__("version", ["1"])),
            ]
            for i, (name, mutate) in enumerate(bad_cases):
                m = copy.deepcopy(man)
                mutate(m["solver"])
                with open(man_path, "w") as f:
                    json.dump(m, f)
                out = os.path.join(t, "bad%d.json" % i)
                rc, log = quiet(extract_pack_v2.main, ["texassolver", batch, "--out", out, "--allow-synthetic"])
                self.assertEqual(rc, 1, "%s: %s" % (name, log))
                self.assertIn(MSG, log)
                self.assertNotIn("[accept]", log)  # rejected before extraction starts
                self.assertIsNone(re.search(r"synthetic-river-1", log), "%s: extraction ran: %s" % (name, log))
                self.assertFalse(os.path.exists(out))
            # valid metadata still works
            with open(man_path, "w") as f:
                json.dump(man, f)
            ok = os.path.join(t, "ok.json")
            rc, log = quiet(extract_pack_v2.main, ["texassolver", batch, "--out", ok, "--allow-synthetic"])
            self.assertEqual(rc, 0, log)
            self.assertTrue(os.path.exists(ok))


if __name__ == "__main__":
    unittest.main()
