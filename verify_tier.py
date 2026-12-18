#!/usr/bin/env python3
"""Pre-pack tier check: every spot in a batch manifest is present, hash-matched, exited 0 and converged.

Usage: python3 verify_tier.py BATCH_DIR [--allow-synthetic]
Exit 0 = batch complete and clean, 1 = any problem.

Run this on a finished batch directory before extract_pack_v2.py builds a tier
pack. It re-checks, from the batch's own files:
  * the manifest itself: non-empty, no duplicate spot_id, sane structure
  * pot, effective_stack and accuracy_target are finite positive numbers
  * input.txt exists and its sha256 matches the manifest (no edited inputs)
  * solver_exit_code.txt exists and reads 0 (no failed or interrupted solves)
  * output_result.json exists and parses as a JSON object
  * a convergence figure exists (tmp_log.txt or solve_stdout.log), is finite
    and not negative (zero is a legitimately converged run), and is at or
    under the spot's accuracy target
  * the tier acceptance cap: the program's documented accuracy target is
    0.5% of pot (acceptance record: retrosolver_pipeline/validator_v2.py
    documents 0.5% of pot as the program target and accepts exploitability
    only at or under the stated target). A manifest accuracy_target may be
    TIGHTER than 0.5% of pot, never looser; a looser manifest target fails
    the spot no matter what the log says. Units: the logged figure is in
    percent of pot on both sources (extract.py's tmp_log "exploitibility"
    and stdout "precent" lines), the same units as the cap
  * units cross-check: when both convergence sources exist they must agree
    (the check in extract.read_convergence). Diagnostic guard, separate
    from acceptance: the logged figure must also clear a plausibility
    ceiling computed from the spot itself, 100 * 2 * (pot +
    effective_stack) / pot, the most the game can possibly move per player
    summed over both players. With the 0.5% cap enforced this ceiling
    cannot fire in practice; it stays as labeled diagnostic defense in
    depth against wrong-unit figures
  * no spot folders sit in spots/ outside the manifest
Everything is recomputed from files; no runner or supervisor claim is trusted.
All checks fail closed: empty or malformed inputs are failures, never passes.
This gate says nothing about EV sanity (evsweep.py) or pack acceptance
(retrosolver_pipeline.validator_v2): those are separate gates.
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from retrosolver_pipeline import BATCH_MANIFEST_SCHEMA  # noqa: E402
from retrosolver_pipeline.canonical import file_sha256  # noqa: E402
from retrosolver_pipeline.extract import SYNTHETIC_MARKER, Reject, read_convergence  # noqa: E402

# Tier acceptance cap, in percent of pot. Acceptance record:
# retrosolver_pipeline/validator_v2.py documents 0.5% of pot as the
# program's accuracy target and accepts an exploitability figure only at
# or under the stated target. A manifest spot may ask for tighter, never
# looser. Units match the logged figure (percent of pot).
TIER_ACCEPTANCE_CAP_PCT_OF_POT = 0.5


def plausibility_ceiling_pct(pot, effective_stack):
    """Diagnostic guard only (not the acceptance bar): the most the game can
    move, summed over both players, as a percent of pot. A logged
    convergence figure past this is in the wrong units or is garbage."""
    return 100.0 * 2.0 * (pot + effective_stack) / pot


def load_manifest(batch_dir):
    """Return (spots, error). Rejects missing, malformed, empty and duplicated manifests."""
    path = os.path.join(batch_dir, "manifest.json")
    if not os.path.isfile(path):
        return None, "manifest.json not found in %s" % batch_dir
    try:
        with open(path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
    except (ValueError, UnicodeDecodeError) as e:
        return None, "manifest.json unparsable: %s" % e
    if not isinstance(manifest, dict) or manifest.get("schema") != BATCH_MANIFEST_SCHEMA:
        return None, "manifest schema is not %s" % BATCH_MANIFEST_SCHEMA
    if not isinstance(manifest.get("spots"), list):
        return None, "manifest.json has no spots list"
    spots = manifest["spots"]
    if not spots:
        return None, "manifest spots list is empty; an empty batch is a failure, not a pass"
    if "list_id" in manifest and not (isinstance(manifest["list_id"], str) and manifest["list_id"].strip()):
        return None, "manifest list_id must be a non-empty string"
    solver = manifest.get("solver")
    if not isinstance(solver, dict):
        return None, "manifest has no solver object"
    if not all(isinstance(solver.get(k), str) and solver[k].strip() for k in ("name", "version")):
        return None, "manifest solver object needs non-empty string name and version"
    seen = set()
    for m in spots:
        if not isinstance(m, dict) or not isinstance(m.get("spot"), dict) \
                or not isinstance(m["spot"].get("spot_id"), str):
            return None, "manifest spot entry lacks a spot_id"
        sid = m["spot"]["spot_id"]
        if not sid.strip():
            return None, "manifest spot entry has an empty spot_id"
        if sid in seen:
            return None, "duplicate spot_id %r in manifest" % sid
        seen.add(sid)
        for k in ("input_file", "input_sha256", "expected_output_file"):
            if not isinstance(m.get(k), str):
                return None, "spot %s: manifest lacks %s" % (sid, k)
    return spots, None


def _positive_finite(x):
    return not isinstance(x, bool) and isinstance(x, (int, float)) and math.isfinite(x) and x > 0


def check_spot(batch_dir, mspot, allow_synthetic):
    """Return a list of failure strings for one manifest spot ([] = clean)."""
    spot = mspot["spot"]
    sid = spot.get("spot_id", "<missing spot_id>")
    failures = []
    for k in ("pot", "effective_stack", "accuracy_target"):
        if not _positive_finite(spot.get(k)):
            failures.append("%s: manifest %s must be a finite positive number, got %r" % (sid, k, spot.get(k)))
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
    target_ok = _positive_finite(spot.get("accuracy_target"))
    if target_ok and spot["accuracy_target"] > TIER_ACCEPTANCE_CAP_PCT_OF_POT:
        failures.append("%s: manifest accuracy_target %r%% of pot loosens the tier acceptance cap %r%% of pot"
                        % (sid, spot["accuracy_target"], TIER_ACCEPTANCE_CAP_PCT_OF_POT))
        target_ok = False
    if target_ok:
        try:
            conv = read_convergence(spot_dir, spot["accuracy_target"])
        except Reject as e:
            failures.append("%s: %s" % (sid, e.detail))
        else:
            value = conv["exploitability_pct_of_pot"]
            if not math.isfinite(value):
                failures.append("%s: logged convergence is not finite: %r" % (sid, value))
            elif value < 0:
                failures.append("%s: logged convergence %r%% of pot is negative; impossible for a real solve"
                                % (sid, value))
            elif _positive_finite(spot.get("pot")) and _positive_finite(spot.get("effective_stack")) \
                    and value > plausibility_ceiling_pct(spot["pot"], spot["effective_stack"]):
                failures.append("%s: diagnostic: logged convergence %r%% of pot exceeds the plausibility "
                                "ceiling %.6g%% (100*2*(pot+effective_stack)/pot); wrong units or garbage"
                                % (sid, value, plausibility_ceiling_pct(spot["pot"], spot["effective_stack"])))
    return failures


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    allow_synthetic = "--allow-synthetic" in argv
    argv = [a for a in argv if a != "--allow-synthetic"]
    if len(argv) != 1:
        print(__doc__)
        return 1
    batch_dir = argv[0]
    spots, err = load_manifest(batch_dir)
    if err:
        print("[fail] %s" % err)
        print("[verify_tier] 0/0 spots clean, 1 problem(s)")
        return 1
    total_failures = []
    clean = 0
    for mspot in spots:
        failures = check_spot(batch_dir, mspot, allow_synthetic)
        if failures:
            total_failures.extend(failures)
            for x in failures:
                print("[fail] %s" % x)
        else:
            clean += 1
    spots_dir = os.path.join(batch_dir, "spots")
    if os.path.isdir(spots_dir):
        expected = {m["spot"]["spot_id"] for m in spots}
        for name in sorted(os.listdir(spots_dir)):
            if name not in expected:
                total_failures.append("spots/%s is not in the manifest" % name)
                print("[fail] spots/%s is not in the manifest" % name)
    print("[verify_tier] %d/%d spots clean, %d problem(s)" % (clean, len(spots), len(total_failures)))
    return 1 if total_failures else 0


if __name__ == "__main__":
    sys.exit(main())
