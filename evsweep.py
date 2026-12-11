#!/usr/bin/env python3
"""EV-bounds sweep over a raw solver batch: every exported EV must satisfy |EV| <= pot + effective_stack.

Usage: python3 evsweep.py BATCH_DIR [--allow-synthetic] [--allow-no-evs]
Exit 0 = every spot swept clean, 1 = any violation or unswept spot.

Why this exists: the acceptance validator (retrosolver_pipeline.validator_v2)
judges convergence claims and recomputes pack arithmetic, but output that is
corrupt in a way that keeps frequencies plausible can still pass it. The one
bound that needs no solver internals is the finiteness of the game: no
decision-node EV can exceed the total chips that can change hands, bounded by
the pot plus the effective stack. An EV outside [-bound, +bound] is impossible
for a real solve and means the output file is corrupt (truncated write,
mixed-up spot folder, bad dump). This is a coarse sanity bound, not a
tightness claim.

This script reads only the batch's own files: manifest.json for the spot
list, pot and effective stack, and each spot's output_result.json for the
EVs. It produces no strategy numbers and changes nothing.
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from retrosolver_pipeline.extract import SYNTHETIC_MARKER  # noqa: E402


def _walk(node, path, out):
    """Collect (path, combo, action_index, value) for every EV in the tree."""
    if not isinstance(node, dict):
        return
    evs_block = node.get("evs")
    if isinstance(evs_block, dict) and isinstance(evs_block.get("evs"), dict):
        for combo, vec in evs_block["evs"].items():
            if isinstance(vec, list):
                for i, v in enumerate(vec):
                    out.append(("/".join(path) or "<root>", combo, i, v))
    kids = node.get("childrens")
    if isinstance(kids, dict):
        for act in sorted(kids):
            _walk(kids[act], path + [act], out)


def sweep_spot(batch_dir, mspot, allow_synthetic):
    """Return (failures, max_abs, bound, ev_count) for one manifest spot."""
    spot = mspot["spot"]
    sid = spot.get("spot_id", "<missing spot_id>")
    failures = []
    try:
        bound = float(spot["pot"]) + float(spot["effective_stack"])
    except (KeyError, TypeError, ValueError):
        return ["%s: manifest spot lacks pot/effective_stack" % sid], 0.0, None, 0
    out_path = os.path.join(batch_dir, *mspot["expected_output_file"].split("/"))
    if not os.path.isfile(out_path):
        return ["%s: %s not found" % (sid, mspot["expected_output_file"])], 0.0, bound, 0
    try:
        with open(out_path, "r", encoding="utf-8") as f:
            tree = json.load(f)
    except (ValueError, UnicodeDecodeError) as e:
        return ["%s: output_result.json unparsable: %s" % (sid, e)], 0.0, bound, 0
    if tree.get(SYNTHETIC_MARKER) and not allow_synthetic:
        return ["%s: synthetic test fixture, not solver output" % sid], 0.0, bound, 0
    entries = []
    _walk(tree, [], entries)
    if not entries:
        return ["%s: no EV blocks in output; sweep says nothing" % sid], 0.0, bound, 0
    max_abs = 0.0
    for path, combo, i, v in entries:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            failures.append("%s: %s %s action %d: non-finite or non-numeric EV %r" % (sid, path, combo, i, v))
            continue
        if abs(v) > max_abs:
            max_abs = abs(v)
        if abs(v) > bound:
            failures.append("%s: %s %s action %d: |EV| %.6g > pot+effective_stack %.6g (impossible)"
                            % (sid, path, combo, i, v, bound))
    return failures, max_abs, bound, len(entries)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    allow_synthetic = "--allow-synthetic" in argv
    allow_no_evs = "--allow-no-evs" in argv
    argv = [a for a in argv if a not in ("--allow-synthetic", "--allow-no-evs")]
    if len(argv) != 1:
        print(__doc__)
        return 1
    batch_dir = argv[0]
    with open(os.path.join(batch_dir, "manifest.json"), "r", encoding="utf-8") as f:
        manifest = json.load(f)
    total_failures = []
    swept = unswept = 0
    for mspot in manifest["spots"]:
        sid = mspot["spot"].get("spot_id", "<missing spot_id>")
        failures, max_abs, bound, ev_count = sweep_spot(batch_dir, mspot, allow_synthetic)
        if failures:
            if ev_count == 0 and allow_no_evs and all("no EV blocks" in x for x in failures):
                unswept += 1
                print("[no-evs] %s: frequencies-only output, not swept" % sid)
                continue
            total_failures.extend(failures)
            for x in failures:
                print("[violation] %s" % x)
        else:
            swept += 1
            print("[swept] %s: %d EVs, max |EV| %.6g of bound %.6g" % (sid, ev_count, max_abs, bound))
    print("[evsweep] %d swept, %d unswept, %d violation(s)" % (swept, unswept, len(total_failures)))
    return 1 if total_failures else 0


if __name__ == "__main__":
    sys.exit(main())
