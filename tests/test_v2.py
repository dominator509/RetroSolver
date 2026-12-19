"""spot_pack.v2 tests. All numbers are SYNTHETIC placeholders, never solver output;
every pack built here carries synthetic_test_data and production verification refuses it."""
import copy
import hashlib
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import batch_generate  # noqa: E402
import extract_pack_v2  # noqa: E402
import synthetic  # noqa: E402
from test_pipeline import quiet  # noqa: E402
from retrosolver_pipeline import pack_v2  # noqa: E402
from retrosolver_pipeline.pack_v2 import CLASSES, PackError, build_pack, compute_pack_hash, validate_pack  # noqa: E402


def synthetic_preflop_spot():
    per_seat = [{"seat": s, "root_ev_chips": 1.0, "se_chips": 0.5 + i * 0.1} for i, s in enumerate(pack_v2.SEATS_6MAX)]
    return {
        "spot_id": "synthetic-preflop", "street": "preflop", "board": [],
        "table": {"format": "6max"}, "positions": {"seats": list(pack_v2.SEATS_6MAX), "first_to_act": "UTG"},
        "hand_keying": "class169", "pot": 300, "stacks": {"effective_stack": 8000},
        "solver": {"name": "synthetic", "version": "0"}, "solver_settings": {}, "run_date": "2026-01-01T00:00:00Z",
        "run_date_source": "synthetic",
        "convergence": {"method": "root_ev_standard_error", "iterations": 10, "per_seat": per_seat, "worst_seat": "BTN",
                        "worst_seat_se_chips": per_seat[-1]["se_chips"], "root_pot_chips": 300,
                        "worst_seat_se_pct_of_pot": 100.0 * per_seat[-1]["se_chips"] / 300, "se_scope": "synthetic", "source": "synthetic"},
        "decision_nodes": [{"path": [], "actor": "UTG", "actions": ["FOLD", "RAISE 500"],
                            "frequencies": {c: [0.25, 0.75] for c in sorted(CLASSES)}, "evs": None}],
        "provenance": {"output_file": "synthetic", "output_sha256": "0" * 64}, "verification": "single_source",
        "synthetic_test_data": True,
    }


def mk(spot, ev_mode="frequencies_only"):
    return build_pack("synthetic-v2", "2026-01-01T00:00:00Z", {"name": "t", "version": "0"}, spot["solver"], [spot], "0" * 64, ev_mode)


class V2PackTests(unittest.TestCase):
    def test_preflop_pack_valid_and_hashed(self):
        p = mk(synthetic_preflop_spot())
        self.assertTrue(validate_pack(p, allow_synthetic=True))
        with self.assertRaises(PackError):
            validate_pack(p)  # synthetic never passes production
        p["spots"][0]["pot"] = 301
        with self.assertRaises(PackError):
            validate_pack(p, allow_synthetic=True)

    def bad(self, mutate, ev_mode="frequencies_only"):
        s = synthetic_preflop_spot(); mutate(s)
        with self.assertRaises(PackError):
            mk(s, ev_mode)

    def test_rejections(self):
        self.bad(lambda s: s.update(board=["Ah", "Kd", "2c"]))                      # preflop has no board
        self.bad(lambda s: s["decision_nodes"][0]["frequencies"].pop("AA"))        # 169 classes required
        self.bad(lambda s: s["decision_nodes"][0]["frequencies"].update(AKx=[0.5, 0.5]))
        self.bad(lambda s: s["decision_nodes"][0]["frequencies"].update(AA=[0.5, 0.6]))  # sum != 1
        self.bad(lambda s: s["decision_nodes"][0].update(evs={c: [0, 0] for c in CLASSES}))  # evs in freq-only
        self.bad(lambda s: s["convergence"].update(worst_seat="SB"))               # must be the max-SE seat
        self.bad(lambda s: s["convergence"].update(worst_seat_se_pct_of_pot=0.1))  # must equal 100*se/pot
        self.bad(lambda s: s["convergence"].update(met_target=True))               # SE makes no target claim
        self.bad(lambda s: s.update(positions={"ip": "BTN", "oop": "BB"}))         # preflop needs 6 seats
        self.bad(lambda s: s.update(hand_keying="combo"))
        self.bad(lambda s: s.update(verification="trusted"))
        self.bad(lambda s: s["decision_nodes"][0].update(actor="P7"))
        self.bad(lambda s: None, ev_mode="full")                                   # full mode needs EVs


class V2SolverMetadataTests(unittest.TestCase):
    """Pack-level and spot-level solver metadata must be nonblank strings; matching malformed values still fail."""

    def valid_pack(self):
        p = mk(synthetic_preflop_spot())
        self.assertTrue(validate_pack(p, allow_synthetic=True))
        return p

    def rehash(self, p):
        p["pack_hash"] = compute_pack_hash(p)
        return p

    def test_matching_malformed_metadata_rejected_with_fresh_hash(self):
        p = self.valid_pack()
        bad_solvers = [
            {"name": "", "version": "0"},
            {"name": "synthetic", "version": "   "},
            {"name": "   ", "version": "   "},
            {"name": 123, "version": "0"},
            {"name": "synthetic", "version": ["0"]},
            {"name": "synthetic"},
            {"version": "0"},
            {},
        ]
        for bad in bad_solvers:
            q = copy.deepcopy(p)
            q["solver"] = copy.deepcopy(bad)
            q["spots"][0]["solver"] = copy.deepcopy(bad)  # identical at both levels
            self.rehash(q)
            with self.assertRaises(PackError) as cm:
                validate_pack(q, allow_synthetic=True)
            self.assertIn("solver name + version required", str(cm.exception), repr(bad))

    def test_pack_level_malformed_metadata_rejected_even_if_spot_valid(self):
        p = self.valid_pack()
        for bad in ({"name": "   ", "version": "0"}, {"name": 123, "version": "0"}, {"name": "synthetic"}):
            q = copy.deepcopy(p)
            q["solver"] = copy.deepcopy(bad)
            self.rehash(q)
            with self.assertRaises(PackError) as cm:
                validate_pack(q, allow_synthetic=True)
            self.assertIn("solver name + version required", str(cm.exception), repr(bad))

    def test_valid_matching_metadata_passes_and_different_metadata_rejects(self):
        p = self.valid_pack()
        q = copy.deepcopy(p)
        good = {"name": "synthetic", "version": "0.1"}
        q["solver"] = copy.deepcopy(good)
        q["spots"][0]["solver"] = copy.deepcopy(good)
        self.rehash(q)
        self.assertTrue(validate_pack(q, allow_synthetic=True))
        # valid but different metadata at the two levels still rejects
        d = copy.deepcopy(q)
        d["spots"][0]["solver"]["version"] = "0.2"
        self.rehash(d)
        with self.assertRaises(PackError) as cm:
            validate_pack(d, allow_synthetic=True)
        self.assertIn("solver differs from pack solver", str(cm.exception))


class V2IdValidationTests(unittest.TestCase):
    """pack_id and spot_id must be nonblank strings; duplicate and valid-ID behavior unchanged."""

    def setUp(self):
        self.p = mk(synthetic_preflop_spot())
        self.assertTrue(validate_pack(self.p, allow_synthetic=True))

    def rehash(self, p):
        p["pack_hash"] = compute_pack_hash(p)
        return p

    def test_pack_id_must_be_nonblank_string(self):
        for bad, msg in (("   ", "pack_id must be a non-empty string"),
                         ("", "pack_id must be a non-empty string"),
                         (123, "pack_id must be a non-empty string"),
                         (["x"], "pack_id must be a non-empty string"),
                         (None, "pack_id must be a non-empty string")):
            q = copy.deepcopy(self.p)
            q["pack_id"] = bad
            self.rehash(q)
            with self.assertRaises(PackError) as cm:
                validate_pack(q, allow_synthetic=True)
            self.assertIn(msg, str(cm.exception), repr(bad))

    def test_spot_id_must_be_nonblank_string_before_duplicates(self):
        for bad in ("   ", "", 123, None, ["x"]):
            q = copy.deepcopy(self.p)
            q["spots"][0]["spot_id"] = bad
            self.rehash(q)
            with self.assertRaises(PackError) as cm:
                validate_pack(q, allow_synthetic=True)
            self.assertIn("spot_id must be a non-empty string", str(cm.exception), repr(bad))

    def test_valid_ids_preserved_exactly(self):
        q = copy.deepcopy(self.p)
        q["pack_id"] = " pack-1 "
        q["spots"][0]["spot_id"] = " spot 1 "
        self.rehash(q)
        self.assertTrue(validate_pack(q, allow_synthetic=True))
        self.assertEqual(q["pack_id"], " pack-1 ")
        self.assertEqual(q["spots"][0]["spot_id"], " spot 1 ")

    def test_exact_duplicate_spot_ids_still_rejected(self):
        q = copy.deepcopy(self.p)
        dup = copy.deepcopy(q["spots"][0])
        q["spots"].append(dup)
        q["spot_count"] = 2
        self.rehash(q)
        with self.assertRaises(PackError) as cm:
            validate_pack(q, allow_synthetic=True)
        self.assertIn("duplicate spot_id in pack", str(cm.exception))


class V2GeneratorMetadataTests(unittest.TestCase):
    """generator.name and generator.version must be nonblank strings; extras and stored values unchanged."""

    def setUp(self):
        self.p = mk(synthetic_preflop_spot())
        self.assertTrue(validate_pack(self.p, allow_synthetic=True))

    def rehash(self, p):
        p["pack_hash"] = compute_pack_hash(p)
        return p

    def test_malformed_generator_rejected(self):
        for bad in ({"name": "t", "version": "   "},
                    {"name": "   ", "version": "0"},
                    {"name": " ", "version": " "},
                    {"name": "t", "version": ""},
                    {"name": "", "version": "0"},
                    {"name": "t"},
                    {"version": "0"},
                    {"name": 123, "version": "0"},
                    {"name": "t", "version": 123},
                    {"name": "t", "version": ["0"]},
                    None,
                    "junk"):
            q = copy.deepcopy(self.p)
            q["generator"] = copy.deepcopy(bad)
            self.rehash(q)
            with self.assertRaises(PackError) as cm:
                validate_pack(q, allow_synthetic=True)
            self.assertIn("generator must have non-empty name and version strings", str(cm.exception), repr(bad))

    def test_valid_generator_with_extras_passes_and_is_unchanged(self):
        q = copy.deepcopy(self.p)
        gen = {"name": "tool", "version": "1.2.3", "extra": {"k": [1, 2]}}
        q["generator"] = copy.deepcopy(gen)
        self.rehash(q)
        self.assertTrue(validate_pack(q, allow_synthetic=True))
        self.assertEqual(q["generator"], gen)
        self.assertEqual(compute_pack_hash(q), q["pack_hash"])
        self.assertIn("extra", q["generator"])


class V2ProvenanceLabelTests(unittest.TestCase):
    """provenance.output_file must be a nonblank string; the SHA-256 check stays separate."""

    def setUp(self):
        self.p = mk(synthetic_preflop_spot())
        self.assertTrue(validate_pack(self.p, allow_synthetic=True))

    def rehash(self, p):
        p["pack_hash"] = compute_pack_hash(p)
        return p

    def test_malformed_output_file_rejected(self):
        for bad in (123, "   ", "", None, ["x"], {"f": 1}):
            q = copy.deepcopy(self.p)
            q["spots"][0]["provenance"]["output_file"] = bad
            self.rehash(q)
            with self.assertRaises(PackError) as cm:
                validate_pack(q, allow_synthetic=True)
            self.assertIn("provenance.output_file must be a non-empty string", str(cm.exception), repr(bad))
        q = copy.deepcopy(self.p)
        q["spots"][0]["provenance"].pop("output_file")
        self.rehash(q)
        with self.assertRaises(PackError) as cm:
            validate_pack(q, allow_synthetic=True)
        self.assertIn("provenance.output_file must be a non-empty string", str(cm.exception))

    def test_valid_labels_pass_and_are_preserved(self):
        for good in ("run/out.txt", " spot-out.json ", "x"):
            q = copy.deepcopy(self.p)
            q["spots"][0]["provenance"]["output_file"] = good
            self.rehash(q)
            self.assertTrue(validate_pack(q, allow_synthetic=True))
            self.assertEqual(q["spots"][0]["provenance"]["output_file"], good)

    def test_sha256_check_unchanged(self):
        q = copy.deepcopy(self.p)
        q["spots"][0]["provenance"]["output_sha256"] = "not-hex"
        self.rehash(q)
        with self.assertRaises(PackError) as cm:
            validate_pack(q, allow_synthetic=True)
        self.assertIn("provenance.output_sha256 must be sha256 hex", str(cm.exception))
        q = copy.deepcopy(self.p)
        q["spots"][0]["provenance"]["output_sha256"] = "  "
        self.rehash(q)
        with self.assertRaises(PackError) as cm:
            validate_pack(q, allow_synthetic=True)
        self.assertIn("sha256", str(cm.exception))
        q = copy.deepcopy(self.p)
        q["spots"][0]["provenance"]["output_sha256"] = "0" * 64
        self.rehash(q)
        self.assertTrue(validate_pack(q, allow_synthetic=True))


class V2EffectiveStackTests(unittest.TestCase):
    """stacks.effective_stack must be finite and positive; pot rules and hashing unchanged."""

    def setUp(self):
        self.p = mk(synthetic_preflop_spot())
        self.assertTrue(validate_pack(self.p, allow_synthetic=True))

    def rehash(self, p):
        p["pack_hash"] = compute_pack_hash(p)
        return p

    def test_zero_negative_and_nonnumeric_rejected(self):
        for bad in (0, 0.0, -1, -0.5, "8000", None, True, [8000]):
            q = copy.deepcopy(self.p)
            q["spots"][0]["stacks"]["effective_stack"] = bad
            self.rehash(q)
            with self.assertRaises(PackError) as cm:
                validate_pack(q, allow_synthetic=True)
            self.assertIn("pot/stacks must be finite positive numbers", str(cm.exception), repr(bad))

    def test_nonfinite_rejected(self):
        spot = copy.deepcopy(self.p["spots"][0])
        for bad in (float("nan"), float("inf"), float("-inf")):
            s = copy.deepcopy(spot)
            s["stacks"]["effective_stack"] = bad
            with self.assertRaises(PackError) as cm:
                pack_v2.validate_spot(s, "frequencies_only")
            self.assertIn("pot/stacks must be finite positive numbers", str(cm.exception), repr(bad))

    def test_valid_positive_integer_and_fractional_stacks_pass(self):
        for good in (1, 8000, 1234.5):
            q = copy.deepcopy(self.p)
            q["spots"][0]["stacks"]["effective_stack"] = good
            self.rehash(q)
            self.assertTrue(validate_pack(q, allow_synthetic=True))
            self.assertEqual(q["spots"][0]["stacks"]["effective_stack"], good)

    def test_pot_rule_unchanged(self):
        q = copy.deepcopy(self.p)
        q["spots"][0]["pot"] = 0
        self.rehash(q)
        with self.assertRaises(PackError):
            validate_pack(q, allow_synthetic=True)


class V2ActionLabelTests(unittest.TestCase):
    """Decision-node action labels must be nonblank strings and unique within a node."""

    def setUp(self):
        self.p = mk(synthetic_preflop_spot())
        self.assertTrue(validate_pack(self.p, allow_synthetic=True))

    def rehash(self, p):
        p["pack_hash"] = compute_pack_hash(p)
        return p

    def test_blank_and_nonnumeric_labels_rejected(self):
        for bad in ("", "   ", 123, None, ["FOLD"]):
            q = copy.deepcopy(self.p)
            q["spots"][0]["decision_nodes"][0]["actions"] = ["FOLD", bad]
            self.rehash(q)
            with self.assertRaises(PackError) as cm:
                validate_pack(q, allow_synthetic=True)
            self.assertIn("actions must be non-empty strings", str(cm.exception), repr(bad))

    def test_duplicate_labels_rejected_with_valid_vectors(self):
        q = copy.deepcopy(self.p)
        node = q["spots"][0]["decision_nodes"][0]
        node["actions"] = ["FOLD", "FOLD"]
        self.rehash(q)
        with self.assertRaises(PackError) as cm:
            validate_pack(q, allow_synthetic=True)
        self.assertIn("duplicate action labels", str(cm.exception))
        # duplicates that differ only by surrounding whitespace are distinct labels (no normalization)
        q2 = copy.deepcopy(self.p)
        node2 = q2["spots"][0]["decision_nodes"][0]
        node2["actions"] = ["FOLD", " FOLD "]
        self.rehash(q2)
        self.assertTrue(validate_pack(q2, allow_synthetic=True))

    def test_valid_distinct_labels_pass_and_order_bytes_preserved(self):
        q = copy.deepcopy(self.p)
        node = q["spots"][0]["decision_nodes"][0]
        labels = ["FOLD", "RAISE 500", " CALL ", "all-in"]
        node["actions"] = list(labels)
        node["frequencies"] = {c: [0.25, 0.25, 0.25, 0.25] for c in sorted(CLASSES)}
        self.rehash(q)
        self.assertTrue(validate_pack(q, allow_synthetic=True))
        self.assertEqual(node["actions"], labels)
        self.assertEqual(set(node["frequencies"]), set(CLASSES))
        self.assertTrue(all(len(v) == len(labels) for v in node["frequencies"].values()))


class V2ActionsContainerTests(unittest.TestCase):
    """Decision-node actions must be a nonempty list before labels or vector lengths are checked."""

    def setUp(self):
        self.p = mk(synthetic_preflop_spot())
        self.assertTrue(validate_pack(self.p, allow_synthetic=True))

    def rehash(self, p):
        p["pack_hash"] = compute_pack_hash(p)
        return p

    def test_string_or_object_actions_rejected_with_valid_vectors(self):
        for bad in ("FOLD", "FOLDRAISE", {"0": "FOLD", "1": "RAISE 500"}, 7, None):
            q = copy.deepcopy(self.p)
            q["spots"][0]["decision_nodes"][0]["actions"] = bad
            self.rehash(q)
            with self.assertRaises(PackError) as cm:
                validate_pack(q, allow_synthetic=True)
            self.assertIn("actions must be a nonempty list", str(cm.exception), repr(bad))

    def test_empty_actions_list_rejected(self):
        q = copy.deepcopy(self.p)
        q["spots"][0]["decision_nodes"][0]["actions"] = []
        self.rehash(q)
        with self.assertRaises(PackError) as cm:
            validate_pack(q, allow_synthetic=True)
        self.assertIn("actions must be a nonempty list", str(cm.exception))

    def test_valid_ordered_lists_still_pass_as_is(self):
        q = copy.deepcopy(self.p)
        node = q["spots"][0]["decision_nodes"][0]
        labels = ["FOLD", "RAISE 500"]
        node["actions"] = list(labels)
        self.rehash(q)
        self.assertTrue(validate_pack(q, allow_synthetic=True))
        self.assertEqual(node["actions"], labels)
        self.assertEqual(list(node["frequencies"]["AA"]), [0.25, 0.75])


class V2PathContainerTests(unittest.TestCase):
    """Decision-node path must be a list of strings before it is formatted into diagnostics."""

    def setUp(self):
        self.p = mk(synthetic_preflop_spot())
        self.assertTrue(validate_pack(self.p, allow_synthetic=True))

    def rehash(self, p):
        p["pack_hash"] = compute_pack_hash(p)
        return p

    def test_string_object_and_nonstring_members_rejected_cleanly(self):
        for bad in ("FOLD", {"0": "FOLD"}, ["FOLD", 1], ["FOLD", None], 7, None):
            q = copy.deepcopy(self.p)
            q["spots"][0]["decision_nodes"][0]["path"] = bad
            self.rehash(q)
            with self.assertRaises(PackError) as cm:
                validate_pack(q, allow_synthetic=True)
            self.assertIn("path must be a list of strings", str(cm.exception), repr(bad))

    def test_root_and_nonroot_paths_allowed_unchanged(self):
        q = copy.deepcopy(self.p)
        self.assertEqual(q["spots"][0]["decision_nodes"][0]["path"], [])
        self.assertTrue(validate_pack(q, allow_synthetic=True))
        q["spots"][0]["decision_nodes"][0]["path"] = ["FOLD", "RAISE 500"]
        self.rehash(q)
        self.assertTrue(validate_pack(q, allow_synthetic=True))
        self.assertEqual(q["spots"][0]["decision_nodes"][0]["path"], ["FOLD", "RAISE 500"])


class V2RunDateSourceTests(unittest.TestCase):
    """run_date_source must be a nonblank string label; no vocabulary, no normalization."""

    def setUp(self):
        self.p = mk(synthetic_preflop_spot())
        self.assertTrue(validate_pack(self.p, allow_synthetic=True))

    def rehash(self, p):
        p["pack_hash"] = compute_pack_hash(p)
        return p

    def test_missing_blank_whitespace_and_nonstring_rejected(self):
        q = copy.deepcopy(self.p)
        q["spots"][0].pop("run_date_source")
        self.rehash(q)
        with self.assertRaises(PackError) as cm:
            validate_pack(q, allow_synthetic=True)
        self.assertIn("missing 'run_date_source'", str(cm.exception))
        for bad in ("", "   ", 123, None, ["x"], {"t": 1}):
            q = copy.deepcopy(self.p)
            q["spots"][0]["run_date_source"] = bad
            self.rehash(q)
            with self.assertRaises(PackError) as cm:
                validate_pack(q, allow_synthetic=True)
            self.assertIn("run_date_source must be a non-empty string", str(cm.exception), repr(bad))

    def test_valid_labels_pass_unchanged(self):
        for good in ("run_finished_at.txt", "log.jsonl last row t", " synthetic-label ", "anything"):
            q = copy.deepcopy(self.p)
            q["spots"][0]["run_date_source"] = good
            self.rehash(q)
            self.assertTrue(validate_pack(q, allow_synthetic=True))
            self.assertEqual(q["spots"][0]["run_date_source"], good)


class V2TimestampShapeTests(unittest.TestCase):
    """pack created_at and spot run_date must be nonblank strings; no parsing or normalization."""

    def setUp(self):
        self.p = mk(synthetic_preflop_spot())
        self.assertTrue(validate_pack(self.p, allow_synthetic=True))

    def rehash(self, p):
        p["pack_hash"] = compute_pack_hash(p)
        return p

    def test_created_at_must_be_nonblank_string(self):
        for bad in ("   ", "", 123, None, ["2026"], {"t": "x"}):
            q = copy.deepcopy(self.p)
            q["created_at"] = bad
            self.rehash(q)
            with self.assertRaises(PackError) as cm:
                validate_pack(q, allow_synthetic=True)
            self.assertIn("created_at must be a non-empty string", str(cm.exception), repr(bad))

    def test_run_date_must_be_nonblank_string(self):
        q = copy.deepcopy(self.p)
        q["spots"][0].pop("run_date")
        self.rehash(q)
        with self.assertRaises(PackError) as cm:
            validate_pack(q, allow_synthetic=True)
        self.assertIn("missing 'run_date'", str(cm.exception))
        for bad in ("   ", "", 123, None, ["2026"], {"t": "x"}):
            q = copy.deepcopy(self.p)
            q["spots"][0]["run_date"] = bad
            self.rehash(q)
            with self.assertRaises(PackError) as cm:
                validate_pack(q, allow_synthetic=True)
            self.assertIn("run_date must be a non-empty string", str(cm.exception), repr(bad))

    def test_valid_timestamps_pass_byte_for_byte(self):
        q = copy.deepcopy(self.p)
        created = "2026-01-01T00:00:00.123456Z"
        run_date = "2026-11-17T23:53:34+00:00"
        q["created_at"] = created
        q["spots"][0]["run_date"] = run_date
        self.rehash(q)
        self.assertTrue(validate_pack(q, allow_synthetic=True))
        self.assertEqual(q["created_at"], created)
        self.assertEqual(q["spots"][0]["run_date"], run_date)


class V2SolverSettingsTests(unittest.TestCase):
    """solver_settings must be a JSON object; contents stay opaque and untouched."""

    def setUp(self):
        self.p = mk(synthetic_preflop_spot())
        self.assertTrue(validate_pack(self.p, allow_synthetic=True))

    def rehash(self, p):
        p["pack_hash"] = compute_pack_hash(p)
        return p

    def test_null_list_and_scalars_rejected(self):
        for bad in (None, [], ["x"], "junk", 5, True, 1.5):
            q = copy.deepcopy(self.p)
            q["spots"][0]["solver_settings"] = bad
            self.rehash(q)
            with self.assertRaises(PackError) as cm:
                validate_pack(q, allow_synthetic=True)
            self.assertIn("solver_settings must be an object", str(cm.exception), repr(bad))

    def test_empty_object_and_opaque_nested_settings_pass_unchanged(self):
        q = copy.deepcopy(self.p)
        q["spots"][0]["solver_settings"] = {}
        self.rehash(q)
        self.assertTrue(validate_pack(q, allow_synthetic=True))
        nested = {"raise": 0.5, "nested": {"x": [1, 2]}, "opaque": None}
        q2 = copy.deepcopy(self.p)
        q2["spots"][0]["solver_settings"] = copy.deepcopy(nested)
        self.rehash(q2)
        self.assertTrue(validate_pack(q2, allow_synthetic=True))
        self.assertEqual(q2["spots"][0]["solver_settings"], nested)
        self.assertEqual(compute_pack_hash(q2), q2["pack_hash"])


class V2SeatsContainerTests(unittest.TestCase):
    """Preflop positions.seats must be a JSON list before the ordered six-seat comparison."""

    def setUp(self):
        self.p = mk(synthetic_preflop_spot())
        self.assertTrue(validate_pack(self.p, allow_synthetic=True))

    def rehash(self, p):
        p["pack_hash"] = compute_pack_hash(p)
        return p

    def test_object_missing_and_wrong_type_rejected(self):
        canonical_obj = {s: i for i, s in enumerate(pack_v2.SEATS_6MAX)}
        bads = (canonical_obj, None, "SB,BB,UTG,HJ,CO,BTN", 7, ("SB", "BB", "UTG", "HJ", "CO", "BTN"))
        for bad in bads:
            q = copy.deepcopy(self.p)
            q["spots"][0]["positions"]["seats"] = bad
            self.rehash(q)
            with self.assertRaises(PackError) as cm:
                validate_pack(q, allow_synthetic=True)
            self.assertIn("positions.seats must be a list of", str(cm.exception), repr(bad))
        q = copy.deepcopy(self.p)
        q["spots"][0]["positions"].pop("seats")
        self.rehash(q)
        with self.assertRaises(PackError) as cm:
            validate_pack(q, allow_synthetic=True)
        self.assertIn("positions.seats must be a list of", str(cm.exception))

    def test_invalid_order_still_rejected(self):
        q = copy.deepcopy(self.p)
        q["spots"][0]["positions"]["seats"] = ["BB", "SB", "UTG", "HJ", "CO", "BTN"]
        self.rehash(q)
        with self.assertRaises(PackError) as cm:
            validate_pack(q, allow_synthetic=True)
        self.assertIn("preflop 6-max needs positions.seats", str(cm.exception))

    def test_valid_ordered_array_passes_unchanged(self):
        q = copy.deepcopy(self.p)
        self.assertEqual(q["spots"][0]["positions"]["seats"], list(pack_v2.SEATS_6MAX))
        self.assertTrue(validate_pack(q, allow_synthetic=True))
        self.assertEqual(q["spots"][0]["positions"]["first_to_act"], "UTG")
        self.assertEqual(q["spots"][0]["positions"]["seats"], ["SB", "BB", "UTG", "HJ", "CO", "BTN"])


class V2SeScopeTests(unittest.TestCase):
    """convergence.se_scope must be a nonblank string for root_ev_standard_error only."""

    def setUp(self):
        self.p = mk(synthetic_preflop_spot())
        self.assertTrue(validate_pack(self.p, allow_synthetic=True))

    def rehash(self, p):
        p["pack_hash"] = compute_pack_hash(p)
        return p

    def exploitability_spot(self):
        s = synthetic_preflop_spot()
        s["street"] = "river"
        s["board"] = ["Ah", "Kd", "2c", "3d", "4s"]
        s["positions"] = {"ip": "BTN", "oop": "BB"}
        s["hand_keying"] = "combo"
        s["ranges"] = {"ip": ["QdJd"], "oop": ["QcJc"]}
        s["convergence"] = {"method": "exploitability", "iterations": 100, "source": "synthetic",
                            "exploitability_pct_of_pot": 0.5, "accuracy_target_pct_of_pot": 1.0,
                            "met_target": True}
        s["decision_nodes"] = [{"path": [], "actor": "ip", "actions": ["CHECK", "BET 100"],
                                "frequencies": {"QdJd": [0.5, 0.5]}, "evs": None}]
        return s

    def test_missing_blank_and_nonstring_se_scope_rejected(self):
        q = copy.deepcopy(self.p)
        q["spots"][0]["convergence"].pop("se_scope")
        self.rehash(q)
        with self.assertRaises(PackError) as cm:
            validate_pack(q, allow_synthetic=True)
        self.assertIn("se_scope must be a non-empty string", str(cm.exception))
        for bad in ("", "   ", 123, None, ["x"], {"s": 1}, 0.5):
            q = copy.deepcopy(self.p)
            q["spots"][0]["convergence"]["se_scope"] = bad
            self.rehash(q)
            with self.assertRaises(PackError) as cm:
                validate_pack(q, allow_synthetic=True)
            self.assertIn("se_scope must be a non-empty string", str(cm.exception), repr(bad))

    def test_valid_labels_preserved_byte_for_byte(self):
        label = "donksolver log.jsonl last chunk: root EV and SE estimated on that chunk's deals only " \
                "(Solver.solve resets the EV accumulator each chunk); Monte Carlo estimate, not an exploitability bound"
        for good in ("chunk", " label ", label):
            q = copy.deepcopy(self.p)
            q["spots"][0]["convergence"]["se_scope"] = good
            self.rehash(q)
            self.assertTrue(validate_pack(q, allow_synthetic=True))
            self.assertEqual(q["spots"][0]["convergence"]["se_scope"], good)

    def test_committed_donksolver_sample_label_preserved(self):
        path = os.path.join(HERE, "..", "samples", "v2", "v2-sample-donksolver-preflop.pack.json")
        with open(path) as f:
            p = json.load(f)
        label = p["spots"][0]["convergence"]["se_scope"]
        self.assertTrue(label.strip())
        self.assertTrue(validate_pack(p, allow_synthetic=True))
        self.assertEqual(p["spots"][0]["convergence"]["se_scope"], label)

    def test_exploitability_pack_without_se_scope_still_passes(self):
        s = self.exploitability_spot()
        self.assertNotIn("se_scope", s["convergence"])
        q = mk(s)
        self.assertTrue(validate_pack(q, allow_synthetic=True))
        self.assertNotIn("se_scope", q["spots"][0]["convergence"])


class V2TexasSolverExtractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); t = self.tmp.name
        self.batch = os.path.join(t, "batch"); sl = os.path.join(t, "list.json")
        with open(sl, "w") as f:
            json.dump(synthetic.SPOT_LIST, f)
        assert quiet(batch_generate.main, [sl, "--out", self.batch])[0] == 0
        self.out = os.path.join(t, "v2.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_freq_only_and_full(self):
        synthetic.write_spot_outputs(self.batch, "synthetic-river-1", synthetic.synthetic_output(evs=False))
        rc, log = quiet(extract_pack_v2.main, ["texassolver", self.batch, "--out", self.out, "--frequencies-only", "--allow-synthetic"])
        self.assertEqual(rc, 0, log)
        with open(self.out) as f:
            p = json.load(f)
        self.assertEqual(p["schema"], "retrosolver.spot_pack.v2")
        s = p["spots"][0]
        self.assertEqual((s["hand_keying"], s["convergence"]["method"], s["verification"]), ("combo", "exploitability", "single_source"))
        self.assertTrue(all(n["evs"] is None for n in s["decision_nodes"]))
        self.assertEqual(compute_pack_hash(p), p["pack_hash"])
        self.assertTrue(validate_pack(p, allow_synthetic=True))
        rc, log = quiet(extract_pack_v2.main, ["texassolver", self.batch, "--out", self.out, "--frequencies-only", "--allow-synthetic"])
        self.assertEqual(rc, 1)  # never overwrites

    def test_full_mode_needs_evs(self):
        synthetic.write_spot_outputs(self.batch, "synthetic-river-1", synthetic.synthetic_output(evs=False))
        rc, log = quiet(extract_pack_v2.main, ["texassolver", self.batch, "--out", self.out, "--allow-synthetic"])
        self.assertEqual(rc, 1, log)
        self.assertFalse(os.path.exists(self.out))

    def test_missing_or_bad_manifest_fails_closed(self):
        synthetic.write_spot_outputs(self.batch, "synthetic-river-1", synthetic.synthetic_output(evs=False))
        man_path = os.path.join(self.batch, "manifest.json")
        with open(man_path) as f:
            man = json.load(f)
        man["schema"] = "retrosolver.batch_manifest.v0"
        with open(man_path, "w") as f:
            json.dump(man, f)
        rc, log = quiet(extract_pack_v2.main, ["texassolver", self.batch, "--out", self.out, "--frequencies-only", "--allow-synthetic"])
        self.assertEqual(rc, 1, log)
        self.assertIn("manifest schema is not", log)
        self.assertFalse(os.path.exists(self.out))
        with open(man_path, "w") as f:
            f.write("{not json")
        rc, log = quiet(extract_pack_v2.main, ["texassolver", self.batch, "--out", self.out, "--frequencies-only", "--allow-synthetic"])
        self.assertEqual(rc, 1, log)
        self.assertIn("manifest.json unparsable", log)
        os.remove(man_path)
        rc, log = quiet(extract_pack_v2.main, ["texassolver", self.batch, "--out", self.out, "--frequencies-only", "--allow-synthetic"])
        self.assertEqual(rc, 1, log)
        self.assertIn("no manifest.json", log)
        self.assertFalse(os.path.exists(self.out))

    def test_manifest_bytes_and_list_id(self):
        synthetic.write_spot_outputs(self.batch, "synthetic-river-1", synthetic.synthetic_output(evs=False))
        man_path = os.path.join(self.batch, "manifest.json")
        with open(man_path) as f:
            man = json.load(f)
        man["list_id"] = 123
        with open(man_path, "w") as f:
            json.dump(man, f)
        rc, log = quiet(extract_pack_v2.main, ["texassolver", self.batch, "--out", self.out, "--frequencies-only", "--allow-synthetic"])
        self.assertEqual(rc, 1, log)
        self.assertIn("list_id", log)
        self.assertFalse(os.path.exists(self.out))
        man["list_id"] = "synthetic-list-1"
        with open(man_path, "w") as f:
            json.dump(man, f)
        with open(man_path, "rb") as f:
            raw = f.read()
        rc, log = quiet(extract_pack_v2.main, ["texassolver", self.batch, "--out", self.out, "--frequencies-only", "--allow-synthetic"])
        self.assertEqual(rc, 0, log)
        with open(self.out) as f:
            p = json.load(f)
        self.assertEqual(p["pack_id"], "v2-synthetic-list-1")
        self.assertEqual(p["source_sha256"], hashlib.sha256(raw).hexdigest())

class V2HardeningTests(unittest.TestCase):
    """The v2 checks fail closed on malformed input and on non-true synthetic markers."""

    def setUp(self):
        with open(os.path.join(HERE, "..", "samples", "v2",
                               "v2-sample-texassolver-turn.pack.json")) as f:
            self.sample = json.load(f)

    def rehash(self, pack):
        pack["pack_hash"] = compute_pack_hash({k: v for k, v in pack.items() if k != "pack_hash"})
        return pack

    def test_false_synthetic_markers_rejected(self):
        p = self.rehash(copy.deepcopy(self.sample))
        p["contains_synthetic_test_data"] = False
        self.rehash(p)
        with self.assertRaises(PackError):
            validate_pack(p)
        q = copy.deepcopy(self.sample)
        q["spots"][0]["synthetic_test_data"] = False
        self.rehash(q)
        with self.assertRaises(PackError):
            validate_pack(q)

    def test_non_object_spot_rejected(self):
        p = copy.deepcopy(self.sample)
        p["spots"] = [1]
        p["spot_count"] = 1
        self.rehash(p)
        with self.assertRaises(PackError):
            validate_pack(p)

    def test_malformed_pack_fields_rejected(self):
        for mutate in (
            lambda p: p.__setitem__("pack_id", ["not", "a", "string"]),
            lambda p: p.__setitem__("created_at", ""),
            lambda p: p.__setitem__("generator", "junk"),
            lambda p: p.__setitem__("hash", "junk"),
            lambda p: p.__setitem__("spots", "junk"),
            lambda p: p.__setitem__("spot_count", True),
            lambda p: p["spots"][0].__setitem__("positions", "junk"),
            lambda p: p["spots"][0].__setitem__("stacks", "junk"),
            lambda p: p["spots"][0].__setitem__("provenance", "junk"),
            lambda p: p["spots"][0]["decision_nodes"].__setitem__(0, "junk"),
        ):
            p = copy.deepcopy(self.sample)
            mutate(p)
            self.rehash(p)
            with self.assertRaises(PackError):
                validate_pack(p)

    def test_verify_pack_cli_rejects_bad_input(self):
        import verify_pack
        from test_pipeline import quiet
        with tempfile.TemporaryDirectory() as d:
            bad_json = os.path.join(d, "bad.json")
            with open(bad_json, "w") as f:
                f.write("{not json")
            rc, log = quiet(verify_pack.main, [bad_json])
            self.assertEqual(rc, 1, log)
            self.assertIn("[invalid]", log)
            not_obj = os.path.join(d, "list.json")
            with open(not_obj, "w") as f:
                f.write("[]")
            rc, log = quiet(verify_pack.main, [not_obj])
            self.assertEqual(rc, 1, log)
            self.assertIn("[invalid]", log)
            rc, log = quiet(verify_pack.main, [os.path.join(d, "missing.json")])
            self.assertEqual(rc, 1, log)
            self.assertIn("[invalid]", log)

    def test_verify_pack_cli_accepts_committed_samples(self):
        import verify_pack
        from test_pipeline import quiet
        for name in ("v2-sample-texassolver-turn.pack.json", "v2-sample-donksolver-preflop.pack.json"):
            path = os.path.join(HERE, "..", "samples", "v2", name)
            rc, log = quiet(verify_pack.main, [path])
            self.assertEqual(rc, 0, log)


class V2DonksolverExtractTests(unittest.TestCase):
    """The donksolver extractor fails closed on malformed dumps and honours the synthetic marker."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); t = self.tmp.name
        self.sid = "synthetic-preflop"
        self.dump, self.run_dir = synthetic.write_donksolver_fixture(t, self.sid)
        self.out = os.path.join(t, "v2-donk.json")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *extra):
        return quiet(extract_pack_v2.main, ["donksolver", self.dump, self.run_dir, "--spot-id", self.sid,
                                             "--out", self.out] + list(extra))

    def test_synthetic_donksolver_dump(self):
        rc, log = self.run_cli()
        self.assertEqual(rc, 1, log)
        self.assertIn("SYNTHETIC_DATA", log)
        self.assertFalse(os.path.exists(self.out))
        rc, log = self.run_cli("--allow-synthetic")
        self.assertEqual(rc, 0, log)
        with open(self.out) as f:
            p = json.load(f)
        s = p["spots"][0]
        self.assertEqual((s["street"], s["hand_keying"], s["convergence"]["method"]),
                         ("preflop", "class169", "root_ev_standard_error"))
        self.assertEqual(s["convergence"]["worst_seat"], "BTN")
        self.assertEqual(p["ev_mode"], "frequencies_only")
        self.assertIs(s.get("synthetic_test_data"), True)
        self.assertTrue(validate_pack(p, allow_synthetic=True))
        with self.assertRaises(PackError):
            validate_pack(p)

    def test_malformed_dump_fails_closed(self):
        with open(self.dump, "w") as f:
            f.write("{not json")
        rc, log = self.run_cli("--allow-synthetic")
        self.assertEqual(rc, 1, log)
        self.assertIn("dump is not valid JSON", log)
        with open(self.dump, "w") as f:
            json.dump([1, 2], f)
        rc, log = self.run_cli("--allow-synthetic")
        self.assertEqual(rc, 1, log)
        self.assertIn("not an object", log)
        with open(self.dump, "w") as f:
            json.dump({"solver": {"name": "donksolver", "version": "0"}}, f)
        rc, log = self.run_cli("--allow-synthetic")
        self.assertEqual(rc, 1, log)
        self.assertIn("files hash record", log)
        os.remove(self.dump)
        rc, log = self.run_cli("--allow-synthetic")
        self.assertEqual(rc, 1, log)
        self.assertIn("dump cannot be read", log)
        self.assertFalse(os.path.exists(self.out))

    def test_unrepresentable_timestamp_fails_closed(self):
        with tempfile.TemporaryDirectory() as t:
            dump, run_dir = synthetic.write_donksolver_fixture(t, self.sid, log_t=10 ** 20)
            out = os.path.join(t, "v2-donk-ts.json")
            rc, log = quiet(extract_pack_v2.main, ["donksolver", dump, run_dir, "--spot-id", self.sid,
                                                   "--out", out, "--allow-synthetic"])
            self.assertEqual(rc, 1, log)
            self.assertIn("not a valid timestamp", log)
            self.assertFalse(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
