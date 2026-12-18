"""SYNTHETIC test fixtures. Every number produced here is a made-up placeholder
for unit tests (0.25/0.75 splits, EVs 1.0/2.0/...). They are NOT solver output,
NOT poker strategy, and are marked with _SYNTHETIC_TEST_FIXTURE so the pipeline
refuses to ship them."""
import json
import os

SYNTHETIC = "_SYNTHETIC_TEST_FIXTURE"

SPOT_LIST = {
    "schema": "retrosolver.spot_list.v1",
    "list_id": "synthetic-unit-test-list",
    "solver": {"name": "TexasSolver", "version": "v0.2.0"},
    "spots": [{
        "spot_id": "synthetic-river-1",
        "positions": {"ip": "BTN", "oop": "BB"},
        "pot": 10, "effective_stack": 20,
        "board": "Qs,Jh,2h,8d,3c",
        "ranges": {"ip": "AA,KK", "oop": "JJ,66"},
        "bet_sizes": {"river": {"oop": {"bet": [50]}, "ip": {"bet": [50]}}},
        "accuracy_target": 0.5,
    }],
}

IP_COMBOS = ["AdAc", "AhAc", "KdKc", "KhKc"]
OOP_COMBOS = ["JdJc", "JsJc", "6d6c", "6h6c"]


def _node(player, actions, combos, children=None, evs=True):
    n = {"node_type": "action_node", "player": player, "actions": actions,
         "strategy": {"actions": actions,
                      "strategy": {c: [0.25, 0.75] if len(actions) == 2 else [1.0 / len(actions)] * len(actions)
                                   for c in combos}}}
    if evs:
        n["evs"] = {"actions": actions, "evs": {c: [float(i + 1) for i in range(len(actions))] for c in combos}}
    if children:
        n["childrens"] = children
    return n


def synthetic_output(evs=True):
    """SYNTHETIC tree shaped like TexasSolver dump_result (+ dump_evs blocks)."""
    root = _node(1, ["CHECK", "BET 5.000000"], OOP_COMBOS, {
        "BET 5.000000": _node(0, ["CALL", "FOLD"], IP_COMBOS, evs=evs),
        "CHECK": _node(0, ["CHECK", "BET 5.000000"], IP_COMBOS, {
            "BET 5.000000": _node(1, ["CALL", "FOLD"], OOP_COMBOS, evs=evs)}, evs=evs),
    }, evs=evs)
    root[SYNTHETIC] = True
    return root


def write_spot_outputs(batch_dir, spot_id, tree=None, log_values=(2.0, 0.4), stdout=True,
                       exit_code="0", finished_at="2026-01-01T00:00:00Z"):
    """Write SYNTHETIC solver output files into a generated batch folder."""
    d = os.path.join(batch_dir, "spots", spot_id)
    if tree is not None:
        with open(os.path.join(d, "output_result.json"), "x") as f:
            json.dump(tree, f)
    if log_values:
        with open(os.path.join(d, "tmp_log.txt"), "x") as f:
            for i, v in enumerate(log_values):
                f.write(json.dumps({"iteration": (i + 1) * 10, "exploitibility": v, "time_ms": 1}) + "\n")
    if stdout and log_values:
        with open(os.path.join(d, "solve_stdout.log"), "x") as f:
            f.write("SYNTHETIC\n" + "".join("Total exploitability %s precent\n" % v for v in log_values))
    if exit_code is not None:
        with open(os.path.join(d, "solver_exit_code.txt"), "x") as f:
            f.write(exit_code + "\n")
    if finished_at is not None:
        with open(os.path.join(d, "run_finished_at.txt"), "x") as f:
            f.write(finished_at + "\n")


def write_donksolver_fixture(t, spot_id="synthetic-preflop", log_t=1767225600):
    """Write a SYNTHETIC donksolver dump + run dir under t; return (dump_path, run_dir)."""
    import hashlib
    from retrosolver_pipeline.pack_v2 import CLASSES
    run = os.path.join(t, "donk_run")
    os.makedirs(run, exist_ok=True)
    cfg = "game=nlhe\nplayers=6\nsb=50\nbb=100\nstack=4000\nrake_pct=0\nrake_cap=0\nno_flop_no_drop=1\n"
    rows = [{"t": log_t, "iterations": 10, "root_ev": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
             "root_ev_se": [0.1, 0.2, 0.3, 0.4, 0.5, 0.6]},
            {"t": log_t, "iterations": 20, "root_ev": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
             "root_ev_se": [0.1, 0.2, 0.3, 0.4, 0.5, 0.6]}]
    blobs = {
        "config.txt": cfg.encode("utf-8"),
        "log.jsonl": "".join(json.dumps(r) + "\n" for r in rows).encode("utf-8"),
        "state.bin": b"SYNTHETIC TEST FIXTURE\n",
        "policy.dpol": b"SYNTHETIC TEST FIXTURE\n",
    }
    for name, data in blobs.items():
        with open(os.path.join(run, name), "wb") as f:
            f.write(data)
    node = {"node_id": "root", "path": [], "actor": "UTG", "actions": ["FOLD", "CALL 100"],
            "kinds": [0, 1], "chips": [0, 100], "fracs": [0.0, 2.0],
            "average_strategy_by_class": {c: [1.0, 0.0] for c in CLASSES}}
    dump = {
        SYNTHETIC: True,
        "solver": {"name": "donksolver", "version": "0.0-synthetic"},
        "files": {name: hashlib.sha256(data).hexdigest() for name, data in blobs.items()},
        "config_text": cfg,
        "iterations": 20,
        "max_depth": 0,
        "class_to_preflop_bucket": {"AA": 0},
        "action_label_note": "SYNTHETIC fixture",
        "decision_nodes": [node],
    }
    dump_path = os.path.join(t, "dump.json")
    with open(dump_path, "w") as f:
        json.dump(dump, f)
    return dump_path, run
