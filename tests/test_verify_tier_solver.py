"""verify_tier manifest solver block: requires a solver object with nonblank string name/version, before per-spot checks. SYNTHETIC fixtures."""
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
import synthetic  # noqa: E402
import verify_tier  # noqa: E402

MSG = "manifest solver object needs non-empty string name and version"


def quiet(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = fn(*a, **k)
    return rc, buf.getvalue()


class VerifyTierSolverBlockTests(unittest.TestCase):
    def test_solver_metadata_rejected_before_spot_checks(self):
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
            # valid batch passes the tier check
            rc, log = quiet(verify_tier.main, [batch, "--allow-synthetic"])
            self.assertEqual(rc, 0, log)
            self.assertIn("1/1 spots clean", log)
            bad_cases = [
                ("missing_solver", lambda m: m.pop("solver", None), "manifest has no solver object"),
                ("nonstr_solver", lambda m: m.__setitem__("solver", "TexasSolver"), "manifest has no solver object"),
                ("missing_name", lambda m: m["solver"].pop("name", None), MSG),
                ("missing_version", lambda m: m["solver"].pop("version", None), MSG),
                ("whitespace_version", lambda m: m["solver"].__setitem__("version", "   "), MSG),
                ("blank_name", lambda m: m["solver"].__setitem__("name", ""), MSG),
                ("nonstr_name", lambda m: m["solver"].__setitem__("name", 123), MSG),
                ("nonstr_version", lambda m: m["solver"].__setitem__("version", ["1"]), MSG),
            ]
            for name, mutate, want_err in bad_cases:
                m = copy.deepcopy(man)
                mutate(m)
                with open(man_path, "w") as f:
                    json.dump(m, f)
                rc, log = quiet(verify_tier.main, [batch, "--allow-synthetic"])
                self.assertEqual(rc, 1, "%s: %s" % (name, log))
                self.assertIn("[fail] %s" % want_err, log)
                # fails before per-spot checks: no per-spot lines, header reports 0/0 spots
                self.assertNotIn("[fail] synthetic-river-1", log)
                self.assertIn("0/0 spots clean", log)
                self.assertEqual(verify_tier.load_manifest(batch), (None, want_err))
            # restoring valid metadata passes again
            with open(man_path, "w") as f:
                json.dump(man, f)
            rc, log = quiet(verify_tier.main, [batch, "--allow-synthetic"])
            self.assertEqual(rc, 0, log)


if __name__ == "__main__":
    unittest.main()
