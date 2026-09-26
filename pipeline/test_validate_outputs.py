#!/usr/bin/env python3
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(__file__))

import validate_outputs


class ValidateOutputsTests(unittest.TestCase):
    def write_json(self, path, obj):
        with open(path, "w") as f:
            json.dump(obj, f)

    def test_malformed_manifest_reports_errors_without_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            dist_dir = os.path.join(tmp, "dist")
            app_dir = os.path.join(tmp, "app")
            os.makedirs(dist_dir)
            os.makedirs(app_dir)

            manifest = {"taxonomy": None, "disciplines": [None]}
            self.write_json(os.path.join(dist_dir, "manifest.json"), manifest)
            self.write_json(os.path.join(app_dir, "manifest.json"), manifest)
            self.write_json(os.path.join(app_dir, "taxonomy.json"), {})
            self.write_json(os.path.join(app_dir, "strength.json"), [])

            output = io.StringIO()
            with (
                patch.object(validate_outputs, "DIST_DIR", dist_dir),
                patch.object(validate_outputs, "APP_RESOURCES_DIR", app_dir),
                contextlib.redirect_stdout(output),
                self.assertRaises(SystemExit) as raised,
            ):
                validate_outputs.main()

        self.assertEqual(raised.exception.code, 1)
        text = output.getvalue()
        self.assertIn("JSON CONTRACT: FAIL", text)
        self.assertIn("manifest.taxonomy must be object", text)
        self.assertNotIn("Traceback", text)


class ValidateClassesTests(unittest.TestCase):
    def errors(self, classes):
        errors = []
        validate_outputs.validate_classes(classes, errors)
        return errors

    def test_minimal_and_full_records_pass(self):
        minimal = {
            "discipline": "core",
            "trainer": "kyle",
            "episode": 146,
            "durationMinutes": 5,
            "releaseDate": "2025-08-04",
        }
        full = {
            **minimal,
            "discipline": "strength",
            "appleId": "1838553294",
            "bodyFocus": "Upper Body",
            "format": "2 moves • 3 rounds",
            "moves": "1. Row\n2. Press",
            "moveTypes": ["Row"],
            "dumbbells": ["2 Heavy"],
        }
        self.assertEqual(self.errors([minimal, full]), [])

    def test_bad_records_are_reported(self):
        bad = {
            "discipline": "yoga",
            "trainer": "Kyle",
            "episode": "146",
            "durationMinutes": 5,
            "releaseDate": "Aug 4",
            "moves": "",
            "extra": True,
        }
        self.assertEqual(
            self.errors([bad]),
            [
                "classes[0] has unknown keys",
                "classes[0].discipline must be strength or core",
                "classes[0].trainer must be a slug",
                "classes[0].episode must be a non-negative int",
                "classes[0].releaseDate invalid",
                "classes[0].moves must be non-empty string or omitted",
            ],
        )

    def test_lookup_key_includes_discipline_and_must_be_unique(self):
        strength = {
            "discipline": "strength",
            "trainer": "kyle",
            "episode": 59,
            "durationMinutes": 20,
            "releaseDate": "2022-07-25",
        }
        core = {**strength, "discipline": "core", "durationMinutes": 10}

        self.assertEqual(self.errors([strength, core]), [])
        self.assertEqual(
            self.errors([strength, core, strength]),
            ["classes[2] repeats lookup key ('strength', 'kyle', 59, '2022-07-25')"],
        )


if __name__ == "__main__":
    unittest.main()
