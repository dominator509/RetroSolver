#!/usr/bin/env python3
"""Pre-pack tier check: every spot in a batch manifest is present, hash-matched, exited 0 and converged.

Usage: python3 verify_tier.py BATCH_DIR [--allow-synthetic]
Exit 0 = batch complete and clean, 1 = any problem.

Run this on a finished batch directory before extract_pack_v2.py builds a tier
pack. It re-checks, from the batch's own files:
  * input.txt exists and its sha256 matches the manifest (no edited inputs)
  * solver_exit_code.txt exists and reads 0 (no failed or interrupted solves)
  * output_result.json exists and parses as a JSON object
  * a convergence figure exists (tmp_log.txt or solve_stdout.log) and is at or
    under the spot's accuracy target
  * no spot folders sit in spots/ outside the manifest
Everything is recomputed from files; no runner or supervisor claim is trusted.
This gate says nothing about EV sanity (evsweep.py) or pack acceptance
(retrosolver_pipeline.validator_v2): those are separate gates.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from retrosolver_pipeline.canonical import file_sha256  # noqa: E402
from retrosolver_pipeline.extract import SYNTHETIC_MARKER, Reject, read_convergence  # noqa: E402


def check_spot(batch_dir, mspot, allow_synthetic):
    """Return a list of failure strings for one manifest spot ([] = clean)."""
    spot = mspot["spot"]
    sid = spot.get("spot_id", "<missing spot_id>")
    failures = []
    in_path = os.path.join(batch_dir, *mspot["input_file"].split("/"))
    if not os.path.isfile(in_path):
        failures.append("%s: input.txt not found" % sid)
    elif file_sha256(in_path) != mspot["input_sha256"]:
        failures.append("%s: input.txt hash differs from manifest" % sid)
    spot_dir = os.path.join(batch_dir, "spots", sid)
    code_path = os.path.join(spot_dir, "solver_exit_code.txt")
    if not os.path.isfile(code_path):
        failures.append("%s: solver_exit_code.txt missing (solve never ran or was interrupted)" % sid)
    else:
        with open(code_path, "r", encoding="utf-8", errors="replace") as f:
            code = f.read().strip()
        if code != "0":
            failures.append("%s: solver exit code %s" % (sid, code))
    out_path = os.path.join(batch_dir, *mspot["expected_output_file"].split("/"))
    if not os.path.isfile(out_path):
        failures.append("%s: %s not found" % (sid, mspot["expected_output_file"]))
    else:
        try:
            with open(out_path, "r", encoding="utf-8") as f:
                tree = json.load(f)
            if not isinstance(tree, dict):
                failures.append("%s: output_result.json top level is not an object" % sid)
            elif tree.get(SYNTHETIC_MARKER) and not allow_synthetic:
                failures.append("%s: synthetic test fixture, not solver output" % sid)
        except (ValueError, UnicodeDecodeError) as e:
            failures.append("%s: output_result.json unparsable: %s" % (sid, e))
    try:
        read_convergence(spot_dir, spot["accuracy_target"])
    except Reject as e:
        failures.append("%s: %s" % (sid, e.detail))
    except (KeyError, TypeError):
        failures.append("%s: manifest spot lacks accuracy_target" % sid)
    return failures


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    allow_synthetic = "--allow-synthetic" in argv
    argv = [a for a in argv if a != "--allow-synthetic"]
    if len(argv) != 1:
        print(__doc__)
        return 1
    batch_dir = argv[0]
    with open(os.path.join(batch_dir, "manifest.json"), "r", encoding="utf-8") as f:
        manifest = json.load(f)
    mspots = manifest["spots"]
    total_failures = []
    clean = 0
    for mspot in mspots:
        failures = check_spot(batch_dir, mspot, allow_synthetic)
        if failures:
            total_failures.extend(failures)
            for x in failures:
                print("[fail] %s" % x)
        else:
            clean += 1
    spots_dir = os.path.join(batch_dir, "spots")
    if os.path.isdir(spots_dir):
        expected = {m["spot"].get("spot_id") for m in mspots}
        for name in sorted(os.listdir(spots_dir)):
            if name not in expected:
                total_failures.append("spots/%s is not in the manifest" % name)
                print("[fail] spots/%s is not in the manifest" % name)
    print("[verify_tier] %d/%d spots clean, %d problem(s)" % (clean, len(mspots), len(total_failures)))
    return 1 if total_failures else 0


if __name__ == "__main__":
    sys.exit(main())
