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

Coverage: on every action node that carries EVs, the EV combos must be
exactly the strategy combos (the same gate extract.parse_action_node applies
as EV_COMBO_MISMATCH). A node with EVs but no readable strategy block is a
failure, because coverage cannot be verified there. This script does NOT
replace the extractor's other gates (combo syntax, board overlap, frequency
sums): those run in extract.parse_action_node during pack build.

Fail-closed rules: an empty or malformed manifest, a duplicate spot_id, a
non-positive or non-finite pot/effective_stack (or a bound that overflows to
a non-finite total), a malformed EV block, malformed child traversal (a
"childrens" value that is not an object, or a child that is not an object),
and a tree mixing EV-bearing and EV-less action nodes are all failures. A
genuine frequencies-only tree (no action node carries an "evs" key at all)
is a distinct outcome: a failure by default, skippable only with
--allow-no-evs.

This script reads only the batch's own files: manifest.json for the spot
list, pot and effective stack, and each spot's output_result.json for the
EVs. It produces no strategy numbers and changes nothing.
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from retrosolver_pipeline import BATCH_MANIFEST_SCHEMA  # noqa: E402
from retrosolver_pipeline.extract import SYNTHETIC_MARKER  # noqa: E402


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
        if not isinstance(m.get("expected_output_file"), str):
            return None, "spot %s: manifest lacks expected_output_file" % sid
    return spots, None


def _positive_finite(x):
    return not isinstance(x, bool) and isinstance(x, (int, float)) and math.isfinite(x) and x > 0


def _strategy_combos(node):
    strat = node.get("strategy")
    if isinstance(strat, dict) and isinstance(strat.get("strategy"), dict) and strat["strategy"]:
        return set(strat["strategy"])
    return None


def _walk(node, path, entries, freq_only_paths, failures):
    """Walk the tree. Collect valid EVs, note EV-less action nodes, fail malformed structure."""
    if not isinstance(node, dict):
        failures.append("%s: malformed child node (not an object)" % ("/".join(path) or "<root>"))
        return
    where = "/".join(path) or "<root>"
    if node.get("node_type") == "action_node":
        actions = node.get("actions")
        if "evs" not in node:
            freq_only_paths.append(where)
        else:
            evs_block = node["evs"]
            ok = isinstance(evs_block, dict) and isinstance(evs_block.get("evs"), dict) and evs_block["evs"]
            if ok and isinstance(actions, list) and evs_block.get("actions") != actions:
                ok = False
            if not ok:
                failures.append("%s: malformed EV block (not a non-empty evs map matching the node actions)" % where)
            else:
                strat_combos = _strategy_combos(node)
                if strat_combos is None:
                    failures.append("%s: EVs present but no readable strategy block; combo coverage unverifiable" % where)
                elif set(evs_block["evs"]) != strat_combos:
                    failures.append("%s: EV combos differ from strategy combos" % where)
                n = len(actions) if isinstance(actions, list) else None
                for combo, vec in evs_block["evs"].items():
                    if not isinstance(vec, list) or (n is not None and len(vec) != n):
                        failures.append("%s: malformed EV block (combo %r is not a list of %s)" % (where, combo, n))
                        continue
                    for i, v in enumerate(vec):
                        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                            failures.append("%s: malformed EV block (%s action %d: non-finite or non-numeric %r)"
                                            % (where, combo, i, v))
                            continue
                        entries.append((where, combo, i, v))
    if "childrens" in node:
        kids = node["childrens"]
        if not isinstance(kids, dict):
            failures.append("%s: malformed childrens (not an object)" % where)
        else:
            for act in sorted(kids):
                _walk(kids[act], path + [act], entries, freq_only_paths, failures)


def sweep_spot(batch_dir, mspot, allow_synthetic):
    """Return (status, failures, max_abs, bound, ev_count).

    status is "swept", "freq_only" (a whole tree with no EV keys; failures
    empty) or "failed" (failures lists the reasons).
    """
    spot = mspot["spot"]
    sid = spot.get("spot_id", "<missing spot_id>")
    failures = []
    pot, stack = spot.get("pot"), spot.get("effective_stack")
    if not _positive_finite(pot) or not _positive_finite(stack):
        return "failed", ["%s: manifest pot/effective_stack must be finite positive numbers, got %r/%r"
                          % (sid, pot, stack)], 0.0, None, 0
    bound = float(pot) + float(stack)
    if not math.isfinite(bound):
        return "failed", ["%s: pot+effective_stack overflows to a non-finite bound from %r/%r"
                          % (sid, pot, stack)], 0.0, None, 0
    out_path = os.path.join(batch_dir, *mspot["expected_output_file"].split("/"))
    if not os.path.isfile(out_path):
        return "failed", ["%s: %s not found" % (sid, mspot["expected_output_file"])], 0.0, bound, 0
    try:
        with open(out_path, "r", encoding="utf-8") as f:
            tree = json.load(f)
    except (ValueError, UnicodeDecodeError) as e:
        return "failed", ["%s: output_result.json unparsable: %s" % (sid, e)], 0.0, bound, 0
    if not isinstance(tree, dict):
        return "failed", ["%s: output_result.json top level is not an object" % sid], 0.0, bound, 0
    if tree.get(SYNTHETIC_MARKER) and not allow_synthetic:
        return "failed", ["%s: synthetic test fixture, not solver output" % sid], 0.0, bound, 0
    entries, freq_only_paths = [], []
    _walk(tree, [], entries, freq_only_paths, failures)
    if failures:
        return "failed", failures, 0.0, bound, len(entries)
    if not entries and freq_only_paths:
        return "freq_only", [], 0.0, bound, 0
    if not entries:
        return "failed", ["%s: no action nodes in output" % sid], 0.0, bound, 0
    if freq_only_paths:
        return "failed", ["%s: %s has no EV block while other action nodes do (mixed output)"
                          % (sid, freq_only_paths[0])], 0.0, bound, len(entries)
    max_abs = 0.0
    for path, combo, i, v in entries:
        if abs(v) > max_abs:
            max_abs = abs(v)
        if abs(v) > bound:
            failures.append("%s: %s %s action %d: |EV| %.6g > pot+effective_stack %.6g (impossible)"
                            % (sid, path, combo, i, v, bound))
    return ("failed" if failures else "swept"), failures, max_abs, bound, len(entries)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    allow_synthetic = "--allow-synthetic" in argv
    allow_no_evs = "--allow-no-evs" in argv
    argv = [a for a in argv if a not in ("--allow-synthetic", "--allow-no-evs")]
    if len(argv) != 1:
        print(__doc__)
        return 1
    spots, err = load_manifest(argv[0])
    if err:
        print("[violation] %s" % err)
        print("[evsweep] 0 swept, 0 unswept, 1 violation(s)")
        return 1
    total_failures = []
    swept = unswept = 0
    for mspot in spots:
        sid = mspot["spot"]["spot_id"]
        status, failures, max_abs, bound, ev_count = sweep_spot(argv[0], mspot, allow_synthetic)
        if status == "freq_only" and allow_no_evs:
            unswept += 1
            print("[no-evs] %s: frequencies-only output, not swept" % sid)
        elif status == "freq_only":
            total_failures.append("%s: no EV blocks in output; sweep says nothing" % sid)
            print("[violation] %s: no EV blocks in output; sweep says nothing" % sid)
        elif status == "failed":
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
