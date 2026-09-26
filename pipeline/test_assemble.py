#!/usr/bin/env python3
import copy
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(__file__))

import assemble
import common

KN = {
    "trainer": "Trainer",
    "duration": "Duration",
    "body_focus": "Body Focus",
    "ep": "Ep",
    "link": "Link",
    "description": "Description",
    "format": "Format",
    "detailed_moves": "Detailed Moves",
    "muscle_groups": "Muscle Groups",
    "equipment": "Equipment",
    "dumbbells": "Dumbbells",
    "moves": "Types of Moves",
    "date": "Date",
}


def row(row_id, link=None):
    return {
        "_id": row_id,
        "trainer": "Sam",
        "duration": "20",
        "body_focus": "Total Body",
        "ep": 7,
        "link": link,
        "description": "SeaTable description",
        "format": None,
        "detailed_moves": None,
        "muscle_groups": ["Shoulders"],
        "equipment": ["Dumbbells"],
        "dumbbells": ["2 Medium"],
        "moves": ["Squat"],
        "date": "2026-01-01",
    }


def catalog_record(workout_id):
    return {
        "id": workout_id,
        "discipline": "strength",
        "title": "Strength with Sam",
        "trainer": "sam",
        "durationMinutes": 20,
        "episode": 7,
        "appleUrl": f"https://fitness.apple.com/us/workout/strength-with-sam/{workout_id}",
        "description": "Apple description",
        "releaseDate": "2026-01-01",
        "facets": {
            "bodyFocus": "total-body",
            "muscleGroups": ["shoulders"],
            "equipment": ["dumbbells"],
            "dumbbells": ["2-medium"],
        },
        "moves": ["squat"],
    }


class BuildCompleteCatalogTests(unittest.TestCase):
    def build_with_rows(self, rows, catalog):
        table = {"rows": copy.deepcopy(rows)}
        with patch.object(assemble, "load_table", return_value=(table, KN, {})):
            return assemble.build_complete_catalog(copy.deepcopy(catalog))

    def test_duplicate_linked_rows_are_all_aliased_to_canonical_record(self):
        workout_id = "1234567890"
        link = f"https://fitness.apple.com/us/workout/strength-with-sam/{workout_id}"

        complete, fallback_count = self.build_with_rows(
            [row("a", link), row("b", link)],
            [catalog_record(workout_id)],
        )

        self.assertEqual(fallback_count, 0)
        self.assertEqual(len(complete), 1)
        self.assertEqual(complete[0]["id"], workout_id)
        self.assertEqual(complete[0]["aliases"], ["seatable-a", "seatable-b"])

    def test_duplicate_linked_rows_without_canonical_record_share_one_fallback(self):
        workout_id = "1234567890"
        link = f"https://fitness.apple.com/us/workout/strength-with-sam/{workout_id}"

        complete, fallback_count = self.build_with_rows(
            [row("a", link), row("b", link)],
            [],
        )

        self.assertEqual(fallback_count, 1)
        self.assertEqual(len(complete), 1)
        self.assertEqual(complete[0]["id"], "seatable-a")
        self.assertEqual(complete[0]["appleUrl"], link)
        self.assertEqual(complete[0]["aliases"], ["seatable-b"])

    def test_incomplete_rows_are_not_published_as_fallbacks(self):
        incomplete = row("draft")
        incomplete["trainer"] = None
        incomplete["duration"] = None
        incomplete["body_focus"] = None
        incomplete["muscle_groups"] = None
        incomplete["moves"] = None

        complete, fallback_count = self.build_with_rows([incomplete], [])

        self.assertEqual(fallback_count, 0)
        self.assertEqual(complete, [])


CORE_KN = {
    "trainer": "Trainer",
    "duration": "Duration",
    "ep": "Ep",
    "link": "Link",
    "format": "Format",
    "wip_moves": "WIP-Moves",
    "dumbbells": "Dumbbells",
    "moves": "Types of Moves",
    "date": "Date",
}


def core_row(row_id):
    return {
        "_id": row_id,
        "trainer": "Kyle",
        "duration": "5 min",
        "ep": 146,
        "link": None,
        "format": "4 moves • 2 rounds",
        "wip_moves": None,
        "dumbbells": None,
        "moves": ["Plank"],
        "date": "2025-08-04",
    }


class ClassRecordTests(unittest.TestCase):
    def record(self, r, kn=KN, discipline="strength", moves_field="Detailed Moves"):
        nk = {v: k for k, v in kn.items()}
        return assemble.class_record(r, nk, {}, discipline, moves_field)

    def test_strength_row_keeps_its_full_move_list(self):
        r = row("a", "https://fitness.apple.com/ca/workout/strength-with-sam/1838553294")
        r["format"] = "2 moves • 3 rounds"
        r["detailed_moves"] = {"text": "Block 1 • Heavy\n\n1. Suitcase squat\n\n2. Hinge\n"}

        self.assertEqual(
            self.record(r),
            {
                "discipline": "strength",
                "trainer": "sam",
                "episode": 7,
                "durationMinutes": 20,
                "releaseDate": "2026-01-01",
                "appleId": "1838553294",
                "bodyFocus": "Total Body",
                "format": "2 moves • 3 rounds",
                "moves": "Block 1 • Heavy\n1. Suitcase squat\n2. Hinge",
                "moveTypes": ["Squat"],
                "dumbbells": ["2 Medium"],
            },
        )

    def test_core_row_reads_its_own_moves_column_and_omits_empty_fields(self):
        record = self.record(core_row("c"), CORE_KN, "core", "WIP-Moves")

        self.assertEqual(
            record,
            {
                "discipline": "core",
                "trainer": "kyle",
                "episode": 146,
                "durationMinutes": 5,
                "releaseDate": "2025-08-04",
                "format": "4 moves • 2 rounds",
                "moveTypes": ["Plank"],
            },
        )

    def test_rows_without_a_lookup_key_are_skipped(self):
        for field in ("trainer", "ep", "duration", "date"):
            r = row("a")
            r[field] = None
            self.assertIsNone(self.record(r), field)

    def test_build_classes_reads_strength_and_core_newest_first(self):
        tables = {
            "Strength": ({"rows": [row("a")]}, KN, {}),
            "Core": ({"rows": [core_row("c")]}, CORE_KN, {}),
        }
        with patch.object(assemble, "load_table", side_effect=lambda name: tables[name]):
            classes = assemble.build_classes()

        self.assertEqual([c["discipline"] for c in classes], ["strength", "core"])

    def test_firewall_needs_both_disciplines(self):
        strength = [{"discipline": "strength"}] * 400
        core = [{"discipline": "core"}] * 300

        self.assertEqual(assemble.classes_firewall(strength + core), [])
        self.assertEqual(
            assemble.classes_firewall(strength),
            ["classes volume collapse: only 0 core records"],
        )
        self.assertEqual(
            assemble.classes_firewall(core[:1]),
            [
                "classes volume collapse: only 0 strength records",
                "classes volume collapse: only 1 core records",
            ],
        )

    def test_core_rows_without_lookup_fields_fail_the_firewall(self):
        broken = core_row("c")
        broken["ep"] = None
        tables = {
            "Strength": ({"rows": [row(str(i)) for i in range(400)]}, KN, {}),
            "Core": ({"rows": [broken] * 300}, CORE_KN, {}),
        }
        with patch.object(assemble, "load_table", side_effect=lambda name: tables[name]):
            classes = assemble.build_classes()

        self.assertEqual(
            assemble.classes_firewall(classes), ["classes volume collapse: only 0 core records"]
        )


class DumbbellLoadTests(unittest.TestCase):
    def load(self, slugs, workout_id="x"):
        # Silence the "empty" warning print during expected-empty cases.
        with patch("builtins.print"):
            return common.dumbbell_load(slugs, workout_id=workout_id)

    def test_plain_tiers(self):
        self.assertEqual(self.load(["2-heavy"]), ["heavy"])
        self.assertEqual(self.load(["1-medium"]), ["medium"])
        self.assertEqual(self.load(["2-light"]), ["light"])
        self.assertEqual(self.load(["bodyweight"]), ["bodyweight"])

    def test_quantity_prefix_is_ignored(self):
        self.assertEqual(self.load(["1-heavy"]), self.load(["2-heavy"]))

    def test_compounds_fold_to_the_heavier_bucket(self):
        self.assertEqual(self.load(["2-medium-heavy"]), ["heavy"])
        self.assertEqual(self.load(["1-medium-heavy"]), ["heavy"])
        self.assertEqual(self.load(["2-light-medium"]), ["medium"])

    def test_named_slugs(self):
        self.assertEqual(self.load(["1-challenging"]), ["medium"])
        self.assertEqual(self.load(["2-you-can-curl-and-press"]), ["medium"])
        self.assertEqual(self.load(["2-you-can-lift-to-the-side"]), ["medium"])

    def test_multiple_slugs_union_in_canonical_order(self):
        self.assertEqual(self.load(["2-heavy", "2-light"]), ["light", "heavy"])

    def test_option_b_guard_drops_bodyweight_when_weights_present(self):
        self.assertEqual(self.load(["2-heavy", "bodyweight"]), ["heavy"])

    def test_unknown_slug_resolves_empty_and_warns(self):
        with patch("builtins.print") as printed:
            self.assertEqual(common.dumbbell_load(["mystery"], workout_id="w1"), [])
        printed.assert_called_once()
        self.assertIn("w1", printed.call_args[0][0])

    def test_bare_optional_without_override_warns_empty(self):
        self.assertEqual(self.load(["optional"], workout_id="unmapped"), [])

    def test_future_super_heavy_parses_via_substring(self):
        self.assertEqual(self.load(["2-super-heavy"]), ["heavy"])

    def test_optional_id_overrides(self):
        self.assertEqual(self.load(["optional"], "1577854883"), ["heavy"])
        self.assertEqual(self.load(["optional"], "1536717998"), ["heavy"])
        self.assertEqual(self.load(["optional"], "1554611034"), ["medium", "heavy"])
        self.assertEqual(self.load(["optional"], "1569935664"), ["light", "medium"])
        self.assertEqual(self.load(["optional"], "1591386110"), ["heavy"])


if __name__ == "__main__":
    unittest.main()
