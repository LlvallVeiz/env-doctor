import json
import os
import tempfile
import unittest

from env_doctor.pathcheck import (
    analyze_path,
    find_duplicates,
    find_missing,
    find_shadowing,
    split_path,
)
from env_doctor.spec import SpecError, load_spec, validate_spec


def make_executable(directory, name):
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("#!/bin/sh\nexit 0\n")
    os.chmod(path, 0o755)
    return path


class TestPathCheck(unittest.TestCase):
    def test_split_drops_empties(self):
        self.assertEqual(split_path("/a::/b:", ":"), ["/a", "/b"])
        self.assertEqual(split_path(""), [])
        self.assertEqual(split_path(None), [])

    def test_duplicates_first_seen_order(self):
        self.assertEqual(find_duplicates(["/a", "/b", "/a", "/b", "/c"]), ["/a", "/b"])
        self.assertEqual(find_duplicates(["/a", "/b"]), [])

    def test_missing_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = os.path.join(tmp, "nope")
            self.assertEqual(find_missing([tmp, missing, missing]), [missing])

    def test_shadowing_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = os.path.join(tmp, "a"), os.path.join(tmp, "b")
            os.makedirs(a)
            os.makedirs(b)
            make_executable(a, "mytool")
            make_executable(b, "mytool")
            make_executable(a, "only-a")
            shadow = find_shadowing([a, b])
            self.assertEqual(list(shadow), ["mytool"])
            self.assertEqual(
                shadow["mytool"],
                [os.path.join(a, "mytool"), os.path.join(b, "mytool")],
            )

    def test_shadowing_named_and_duplicate_dir_not_self_shadow(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_executable(tmp, "mytool")
            self.assertEqual(find_shadowing([tmp, tmp]), {})
            self.assertEqual(find_shadowing([tmp], names=["mytool"]), {})
            self.assertEqual(find_shadowing([tmp], names=["absent"]), {})

    def test_analyze_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = os.path.join(tmp, "gone")
            path_str = os.pathsep.join([tmp, tmp, missing])
            result = analyze_path(path_str)
            self.assertEqual(result["entries"], [tmp, tmp, missing])
            self.assertEqual(result["duplicates"], [tmp])
            self.assertEqual(result["missing"], [missing])
            self.assertNotIn(tmp, result["non_writable"])


class TestSpecValidation(unittest.TestCase):
    def test_minimal_spec_defaults(self):
        spec = validate_spec({})
        self.assertEqual(spec["tools"], [])
        self.assertEqual(spec["env"], [])
        self.assertEqual(spec["ports"], [])
        self.assertIsNone(spec["disk"])
        self.assertTrue(spec["path_checks"])

    def test_full_spec_normalised(self):
        spec = validate_spec({
            "tools": [{"name": "python3", "min": "v3.10", "max": "3.13.99"}],
            "env": ["HOME", {"name": "EDITOR", "required": False, "level": "warn"}],
            "ports": [8000, {"port": 3000, "expect": "in_use"}],
            "disk": {"min_free_gb": 5},
        })
        self.assertEqual(spec["tools"][0]["min"], "3.10.0")
        self.assertEqual(spec["env"][0], {"name": "HOME", "required": True, "level": "fail"})
        self.assertEqual(spec["ports"][0]["expect"], "free")
        self.assertEqual(spec["ports"][1]["expect"], "in_use")
        self.assertEqual(spec["disk"], {"path": ".", "min_free_gb": 5.0})

    def test_env_vars_alias(self):
        spec = validate_spec({"env_vars": [{"name": "HOME"}]})
        self.assertEqual(spec["env"][0]["name"], "HOME")
        with self.assertRaises(SpecError):
            validate_spec({"env": [], "env_vars": []})

    def test_top_level_must_be_object(self):
        with self.assertRaises(SpecError):
            validate_spec([1, 2, 3])

    def test_unknown_keys_rejected(self):
        with self.assertRaises(SpecError):
            validate_spec({"toolz": []})
        with self.assertRaises(SpecError):
            validate_spec({"tools": [{"name": "git", "minimum": "2.0"}]})

    def test_tool_errors(self):
        for bad in (
            {"tools": "git"},
            {"tools": [{"min": "1.0"}]},
            {"tools": [{"name": "git", "min": "banana"}]},
            {"tools": [{"name": "git", "min": "3.0", "max": "2.0"}]},
        ):
            with self.assertRaises(SpecError, msg=str(bad)):
                validate_spec(bad)

    def test_env_errors(self):
        for bad in (
            {"env": [{"required": True}]},
            {"env": [{"name": "X", "level": "error"}]},
            {"env": [{"name": "X", "pattern": "([unclosed"}]},
        ):
            with self.assertRaises(SpecError, msg=str(bad)):
                validate_spec(bad)

    def test_port_errors(self):
        for bad in (
            {"ports": [0]},
            {"ports": [70000]},
            {"ports": [{"port": "8000"}]},
            {"ports": [{"port": 80, "expect": "busy"}]},
        ):
            with self.assertRaises(SpecError, msg=str(bad)):
                validate_spec(bad)

    def test_disk_errors(self):
        with self.assertRaises(SpecError):
            validate_spec({"disk": {"min_free_gb": -1}})
        with self.assertRaises(SpecError):
            validate_spec({"disk": "lots"})

    def test_load_spec_round_trip_and_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = os.path.join(tmp, "doctor.json")
            with open(good, "w", encoding="utf-8") as fh:
                json.dump({"tools": [{"name": "git"}]}, fh)
            self.assertEqual(load_spec(good)["tools"][0]["name"], "git")

            broken = os.path.join(tmp, "broken.json")
            with open(broken, "w", encoding="utf-8") as fh:
                fh.write("{not json")
            with self.assertRaises(SpecError):
                load_spec(broken)
            with self.assertRaises(SpecError):
                load_spec(os.path.join(tmp, "absent.json"))


if __name__ == "__main__":
    unittest.main()
