import unittest

from env_doctor.versions import (
    SemVer,
    compare_versions,
    extract_version,
    parse_semver,
    satisfies,
)


class TestParseSemver(unittest.TestCase):
    def test_full(self):
        self.assertEqual(parse_semver("1.2.3"), SemVer(1, 2, 3))

    def test_v_prefix(self):
        self.assertEqual(parse_semver("v20.11.0"), SemVer(20, 11, 0))

    def test_two_and_one_component(self):
        self.assertEqual(parse_semver("3.12"), SemVer(3, 12, 0))
        self.assertEqual(parse_semver("18"), SemVer(18, 0, 0))

    def test_prerelease_and_build_ignored(self):
        self.assertEqual(parse_semver("1.2.3-beta.1"), SemVer(1, 2, 3))
        self.assertEqual(parse_semver("1.2.3+build.5"), SemVer(1, 2, 3))

    def test_invalid(self):
        for bad in ("", "abc", "1.x.3", "1.2.3.4", "-1.2.3", "v"):
            with self.assertRaises(ValueError, msg=bad):
                parse_semver(bad)

    def test_non_string(self):
        with self.assertRaises(ValueError):
            parse_semver(123)  # type: ignore[arg-type]

    def test_str_and_ordering(self):
        self.assertEqual(str(SemVer(3, 12, 4)), "3.12.4")
        self.assertLess(SemVer(1, 9, 9), SemVer(1, 10, 0))
        self.assertGreater(SemVer(2, 0, 0), SemVer(1, 99, 99))


class TestExtractVersion(unittest.TestCase):
    def test_python(self):
        self.assertEqual(extract_version("Python 3.12.4"), SemVer(3, 12, 4))

    def test_node(self):
        self.assertEqual(extract_version("v20.11.0\n"), SemVer(20, 11, 0))

    def test_git(self):
        self.assertEqual(extract_version("git version 2.43.0"), SemVer(2, 43, 0))

    def test_go(self):
        self.assertEqual(
            extract_version("go version go1.21.5 linux/amd64"), SemVer(1, 21, 5)
        )

    def test_rustc(self):
        self.assertEqual(
            extract_version("rustc 1.75.0 (82e1608df 2023-12-21)"),
            SemVer(1, 75, 0),
        )

    def test_java_openjdk(self):
        out = 'openjdk version "17.0.9" 2023-10-17\nOpenJDK Runtime Environment'
        self.assertEqual(extract_version(out), SemVer(17, 0, 9))

    def test_java_legacy_update_suffix(self):
        self.assertEqual(
            extract_version('java version "1.8.0_391"'), SemVer(1, 8, 0)
        )

    def test_no_version(self):
        self.assertIsNone(extract_version("no numbers here"))
        self.assertIsNone(extract_version(""))
        self.assertIsNone(extract_version(None))


class TestCompareAndSatisfies(unittest.TestCase):
    def test_compare(self):
        self.assertEqual(compare_versions("1.2.3", "1.2.4"), -1)
        self.assertEqual(compare_versions("v2.0.0", "2.0.0"), 0)
        self.assertEqual(compare_versions("3.0", "2.9.9"), 1)

    def test_satisfies_min(self):
        self.assertTrue(satisfies("3.12.4", min_version="3.10"))
        self.assertFalse(satisfies("3.9.9", min_version="3.10"))

    def test_satisfies_max_inclusive(self):
        self.assertTrue(satisfies("3.13.0", max_version="3.13.0"))
        self.assertFalse(satisfies("3.13.1", max_version="3.13.0"))

    def test_satisfies_range_and_unbounded(self):
        self.assertTrue(satisfies("2.0.0", "1.0", "3.0"))
        self.assertFalse(satisfies("4.0.0", "1.0", "3.0"))
        self.assertTrue(satisfies("99.0.0"))


if __name__ == "__main__":
    unittest.main()
