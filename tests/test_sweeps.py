"""Regression tests for evsweep.py and verify_tier.py.

Every number here comes from tests/synthetic.py and is SYNTHETIC. These tests
lock in the fail-closed behavior an independent review required: empty or
duplicated manifests, malformed EV blocks (distinct from genuine
frequencies-only output), and non-finite or non-positive numeric settings
must all be failures, never passes.
"""
import contextlib
import io
import json
import math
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
import synthetic  # noqa: E402
import verify_tier  # noqa: E402

SID = "synthetic-river-1"


def quiet(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = fn(*a, **k)
    return rc, buf.getvalue()


class SweepBatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.batch = os.path.join(self.tmp.name, "batch")
        sl = os.path.join(self.tmp.name, "list.json")
        with open(sl, "w") as f:
            json.dump(synthetic.SPOT_LIST, f)
        assert quiet(batch_generate.main, [sl, "--out", self.batch])[0] == 0
        synthetic.write_spot_outputs(self.batch, SID, synthetic.synthetic_output())

    def tearDown(self):
        self.tmp.cleanup()

    def mutate_manifest(self, fn):
        path = os.path.join(self.batch, "manifest.json")
        with open(path) as f:
            m = json.load(f)
        fn(m)
        with open(path, "w") as f:
            json.dump(m, f)

    def mutate_output(self, fn):
        path = os.path.join(self.batch, "spots", SID, "output_result.json")
        with open(path) as f:
            t = json.load(f)
        fn(t)
        with open(path, "w") as f:
            json.dump(t, f)

    def evsweep(self, *extra):
        return quiet(evsweep.main, [self.batch, "--allow-synthetic"] + list(extra))

    def verify_tier(self):
        return quiet(verify_tier.main, [self.batch, "--allow-synthetic"])

    # Clean baselines
    def test_clean_batch_passes_both(self):
        rc, log = self.evsweep()
        self.assertEqual(rc, 0, log)
        rc, log = self.verify_tier()
        self.assertEqual(rc, 0, log)

    # Empty and duplicated manifests fail closed
    def test_empty_manifest_fails_both(self):
        self.mutate_manifest(lambda m: m.__setitem__("spots", []))
        rc, log = self.evsweep()
        self.assertEqual(rc, 1)
        self.assertIn("empty", log)
        rc, log = self.verify_tier()
        self.assertEqual(rc, 1)
        self.assertIn("empty", log)

    def test_duplicate_spot_id_fails_both(self):
        self.mutate_manifest(lambda m: m["spots"].append(dict(m["spots"][0])))
        self.assertEqual(self.evsweep()[0], 1)
        self.assertEqual(self.verify_tier()[0], 1)

    def test_missing_manifest_fails_both(self):
        os.remove(os.path.join(self.batch, "manifest.json"))
        self.assertEqual(self.evsweep()[0], 1)
        self.assertEqual(self.verify_tier()[0], 1)

    # Non-finite / non-positive numeric settings fail closed
    def test_nonfinite_pot_fails_evsweep(self):
        for bad in (math.nan, math.inf, -math.inf, 0, -5):
            self.mutate_manifest(lambda m, b=bad: m["spots"][0]["spot"].__setitem__("pot", b))
            rc, log = self.evsweep()
            self.assertEqual(rc, 1, "pot=%r" % bad)
            self.assertIn("finite positive", log)

    def test_nonfinite_accuracy_target_fails_verify_tier(self):
        spot_dir = os.path.join(self.batch, "spots", SID)
        with open(os.path.join(spot_dir, "tmp_log.txt"), "w") as f:
            f.write(json.dumps({"iteration": 10, "exploitibility": 500.0}) + "\n")
        with open(os.path.join(spot_dir, "solve_stdout.log"), "w") as f:
            f.write("Total exploitability 500.0 precent\n")
        for bad in (math.nan, math.inf, 0, -1):
            self.mutate_manifest(lambda m, b=bad: m["spots"][0]["spot"].__setitem__("accuracy_target", b))
            rc, log = self.verify_tier()
            self.assertEqual(rc, 1, "accuracy_target=%r" % bad)

    def test_not_converged_fails_verify_tier(self):
        spot_dir = os.path.join(self.batch, "spots", SID)
        with open(os.path.join(spot_dir, "tmp_log.txt"), "w") as f:
            f.write(json.dumps({"iteration": 10, "exploitibility": 500.0}) + "\n")
        os.remove(os.path.join(spot_dir, "solve_stdout.log"))
        rc, log = self.verify_tier()
        self.assertEqual(rc, 1)
        self.assertIn("exploitability", log)

    # EV content checks
    def test_impossible_ev_fails_evsweep(self):
        def bad(t):
            t["evs"]["evs"]["JdJc"][0] = 999.0  # true bound is 30
        self.mutate_output(bad)
        rc, log = self.evsweep()
        self.assertEqual(rc, 1)
        self.assertIn("impossible", log)

    def test_malformed_ev_blocks_fail_evsweep(self):
        cases = [
            lambda t: t.__setitem__("evs", "junk"),
            lambda t: t.__setitem__("evs", {"actions": t["actions"]}),
            lambda t: t["evs"].__setitem__("actions", ["CHECK"]),
            lambda t: t["evs"]["evs"].__setitem__("JdJc", "junk"),
            lambda t: t["evs"]["evs"].__setitem__("JdJc", [float("nan"), 1.0]),
        ]
        for mutate in cases:
            self.mutate_output(mutate)
            rc, log = self.evsweep()
            self.assertEqual(rc, 1, log)
            self.assertIn("malformed EV block", log)
            # restore a clean tree for the next case
            path = os.path.join(self.batch, "spots", SID, "output_result.json")
            with open(path, "w") as f:
                json.dump(synthetic.synthetic_output(), f)

    def test_frequencies_only_distinct_from_malformed(self):
        path = os.path.join(self.batch, "spots", SID, "output_result.json")
        with open(path, "w") as f:
            json.dump(synthetic.synthetic_output(evs=False), f)
        rc, log = self.evsweep()
        self.assertEqual(rc, 1)
        self.assertIn("no EV blocks", log)
        self.assertNotIn("malformed", log)
        rc, log = self.evsweep("--allow-no-evs")
        self.assertEqual(rc, 0, log)

    def test_mixed_evs_and_freq_only_fails_evsweep(self):
        def mixed(t):
            del t["childrens"]["BET 5.000000"]["evs"]  # child keeps no evs key, root keeps its own
        self.mutate_output(mixed)
        rc, log = self.evsweep()
        self.assertEqual(rc, 1)
        self.assertIn("mixed output", log)

    # verify_tier file checks
    def test_bad_exit_code_fails_verify_tier(self):
        with open(os.path.join(self.batch, "spots", SID, "solver_exit_code.txt"), "w") as f:
            f.write("9009\n")
        rc, log = self.verify_tier()
        self.assertEqual(rc, 1)
        self.assertIn("9009", log)

    def test_tampered_input_fails_verify_tier(self):
        with open(os.path.join(self.batch, "spots", SID, "input.txt"), "a") as f:
            f.write("x")
        rc, log = self.verify_tier()
        self.assertEqual(rc, 1)
        self.assertIn("hash differs", log)

    def test_missing_output_fails_verify_tier(self):
        os.remove(os.path.join(self.batch, "spots", SID, "output_result.json"))
        rc, log = self.verify_tier()
        self.assertEqual(rc, 1)
        self.assertIn("not found", log)

    def test_extra_spot_folder_fails_verify_tier(self):
        os.mkdir(os.path.join(self.batch, "spots", "stray-folder"))
        rc, log = self.verify_tier()
        self.assertEqual(rc, 1)
        self.assertIn("not in the manifest", log)

    def set_convergence(self, value, stdout_value=None):
        spot_dir = os.path.join(self.batch, "spots", SID)
        with open(os.path.join(spot_dir, "tmp_log.txt"), "w") as f:
            f.write(json.dumps({"iteration": 10, "exploitibility": value}) + "\n")
        with open(os.path.join(spot_dir, "solve_stdout.log"), "w") as f:
            f.write("Total exploitability %s precent\n" % (value if stdout_value is None else stdout_value))

    # Convergence sign, units and plausibility ceiling
    def test_zero_convergence_passes_verify_tier(self):
        self.set_convergence(0.0)
        rc, log = self.verify_tier()
        self.assertEqual(rc, 0, log)

    def test_negative_convergence_fails_verify_tier(self):
        self.set_convergence(-1.0)
        rc, log = self.verify_tier()
        self.assertEqual(rc, 1)
        self.assertIn("negative", log)

    def test_nonfinite_convergence_fails_verify_tier(self):
        self.set_convergence(float("nan"))
        self.assertEqual(self.verify_tier()[0], 1)

    def test_convergence_source_mismatch_fails_verify_tier(self):
        # tmp_log and stdout disagree: the units confirmation rejects it
        self.set_convergence(0.4, stdout_value=0.004)
        rc, log = self.verify_tier()
        self.assertEqual(rc, 1)
        self.assertIn("stdout", log)

    def test_tier_cap_boundary(self):
        # The recorded tier acceptance cap is 0.5% of pot: at it passes,
        # just over it fails, whatever the manifest asks for.
        self.set_convergence(0.5)
        rc, log = self.verify_tier()
        self.assertEqual(rc, 0, log)
        self.set_convergence(0.51)
        rc, log = self.verify_tier()
        self.assertEqual(rc, 1)
        self.assertIn("exploitability", log)

    def test_manifest_target_may_not_loosen_cap(self):
        # A looser manifest target fails the spot even when the logged
        # figure is itself under the cap.
        self.set_convergence(0.3)
        self.mutate_manifest(lambda m: m["spots"][0]["spot"].__setitem__("accuracy_target", 1.0))
        rc, log = self.verify_tier()
        self.assertEqual(rc, 1)
        self.assertIn("loosens", log)

    def test_tighter_manifest_target_applies(self):
        self.mutate_manifest(lambda m: m["spots"][0]["spot"].__setitem__("accuracy_target", 0.25))
        self.set_convergence(0.4)
        rc, log = self.verify_tier()
        self.assertEqual(rc, 1)
        self.assertIn("exploitability", log)
        self.set_convergence(0.1)
        rc, log = self.verify_tier()
        self.assertEqual(rc, 0, log)

    def test_plausibility_ceiling_is_diagnostic(self):
        # With the 0.5% cap enforced the ceiling cannot fire on a verdict;
        # it stays as a labeled diagnostic guard. Check its arithmetic.
        self.assertEqual(verify_tier.plausibility_ceiling_pct(10, 20), 600.0)

    # Child traversal and total-bound overflow
    def test_malformed_childrens_fails_evsweep(self):
        self.mutate_output(lambda t: t.__setitem__("childrens", "junk"))
        rc, log = self.evsweep()
        self.assertEqual(rc, 1)
        self.assertIn("childrens", log)

    def test_non_dict_child_fails_evsweep(self):
        self.mutate_output(lambda t: t["childrens"].__setitem__("BET 5.000000", "junk"))
        rc, log = self.evsweep()
        self.assertEqual(rc, 1)
        self.assertIn("malformed child", log)

    def test_nonfinite_total_bound_fails_evsweep(self):
        def big(m):
            m["spots"][0]["spot"]["pot"] = 1e308
            m["spots"][0]["spot"]["effective_stack"] = 1e308
        self.mutate_manifest(big)
        rc, log = self.evsweep()
        self.assertEqual(rc, 1)
        self.assertIn("non-finite", log)

    # EV/strategy combo coverage
    def test_ev_strategy_coverage_mismatch_fails_evsweep(self):
        self.mutate_output(lambda t: t["evs"]["evs"].__setitem__("AhAd", [1.0, 2.0]))
        rc, log = self.evsweep()
        self.assertEqual(rc, 1)
        self.assertIn("differ from strategy", log)

    def test_evs_without_strategy_block_fails_evsweep(self):
        self.mutate_output(lambda t: t.pop("strategy"))
        rc, log = self.evsweep()
        self.assertEqual(rc, 1)
        self.assertIn("coverage", log)

    # Synthetic marker is refused without the flag
    def test_synthetic_refused_without_flag(self):
        self.assertEqual(quiet(evsweep.main, [self.batch])[0], 1)
        self.assertEqual(quiet(verify_tier.main, [self.batch])[0], 1)


if __name__ == "__main__":
    unittest.main()
