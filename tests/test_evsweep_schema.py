"""evsweep manifest schema: reject missing, unknown or non-string schema before sweeping. SYNTHETIC fixtures."""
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
import synthetic  # noqa: E402
from retrosolver_pipeline import BATCH_MANIFEST_SCHEMA  # noqa: E402

MSG = "manifest schema is not %s" % BATCH_MANIFEST_SCHEMA


def quiet(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = fn(*a, **k)
    return rc, buf.getvalue()


class EvsweepSchemaTests(unittest.TestCase):
    def test_schema_validated_before_sweeping(self):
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
            self.assertEqual(man.get("schema"), BATCH_MANIFEST_SCHEMA)
            rc, log = quiet(evsweep.main, [batch, "--allow-synthetic"])
            self.assertEqual(rc, 0, log)
            self.assertIn("1 swept, 0 unswept, 0 violation(s)", log)
            bad_cases = [
                ("missing", lambda m: m.pop("schema", None)),
                ("unknown", lambda m: m.__setitem__("schema", BATCH_MANIFEST_SCHEMA + ".next")),
                ("empty", lambda m: m.__setitem__("schema", "")),
                ("nonstr", lambda m: m.__setitem__("schema", 123)),
                ("null", lambda m: m.__setitem__("schema", None)),
            ]
            for name, mutate in bad_cases:
                m = copy.deepcopy(man)
                mutate(m)
                with open(man_path, "w") as f:
                    json.dump(m, f)
                rc, log = quiet(evsweep.main, [batch, "--allow-synthetic"])
                self.assertEqual(rc, 1, "%s: %s" % (name, log))
                self.assertIn("[violation] %s" % MSG, log)
                self.assertNotIn("[swept]", log)  # fails before any spot is swept
                self.assertIn("0 swept, 0 unswept, 1 violation(s)", log)
                self.assertEqual(evsweep.load_manifest(batch), (None, MSG))
            # known schema still passes after restoring
            with open(man_path, "w") as f:
                json.dump(man, f)
            rc, log = quiet(evsweep.main, [batch, "--allow-synthetic"])
            self.assertEqual(rc, 0, log)


if __name__ == "__main__":
    unittest.main()
