import contextlib
import io
import json
import os
import socket
import subprocess
import tempfile
import unittest
from collections import namedtuple

from env_doctor.checks import (
    CheckResult,
    check_disk,
    check_env_vars,
    check_ports,
    check_tool,
    is_port_in_use,
)
from env_doctor.cli import main
from env_doctor.report import Report

FAKE_OUTPUTS = {
    "python3": "Python 3.12.4",
    "node": "v20.11.0",
    "git": "git version 2.43.0",
    "go": "go version go1.21.5 linux/amd64",
    "rustc": "rustc 1.75.0 (82e1608df 2023-12-21)",
    "java": 'openjdk version "17.0.9" 2023-10-17',
}


def fake_runner(command, timeout=5.0):
    return 0, FAKE_OUTPUTS[command[0]]


def fake_which(name):
    return f"/usr/bin/{name}" if name in FAKE_OUTPUTS else None


class TestToolChecks(unittest.TestCase):
    def test_pass_with_min(self):
        result = check_tool(
            {"name": "python3", "min": "3.10"}, runner=fake_runner, which=fake_which
        )
        self.assertEqual(result.status, "pass")
        self.assertEqual(result.details["version"], "3.12.4")

    def test_go_and_java_command_shapes(self):
        seen = []

        def runner(command, timeout=5.0):
            seen.append(command)
            return fake_runner(command, timeout)

        check_tool({"name": "go"}, runner=runner, which=fake_which)
        check_tool({"name": "java"}, runner=runner, which=fake_which)
        self.assertEqual(seen, [["go", "version"], ["java", "-version"]])

    def test_too_old_fails_required_warns_optional(self):
        old = check_tool(
            {"name": "node", "min": "21"}, runner=fake_runner, which=fake_which
        )
        self.assertEqual(old.status, "fail")
        optional = check_tool(
            {"name": "node", "min": "21", "required": False},
            runner=fake_runner, which=fake_which,
        )
        self.assertEqual(optional.status, "warn")

    def test_missing_tool(self):
        result = check_tool({"name": "cobol"}, runner=fake_runner, which=fake_which)
        self.assertEqual(result.status, "fail")
        self.assertIn("not found", result.message)

    def test_unparseable_output(self):
        result = check_tool(
            {"name": "git"},
            runner=lambda cmd, timeout=5.0: (0, "hello"),
            which=fake_which,
        )
        self.assertEqual(result.status, "fail")

    def test_timeout(self):
        def slow(command, timeout=5.0):
            raise subprocess.TimeoutExpired(command, timeout)

        result = check_tool({"name": "git"}, runner=slow, which=fake_which)
        self.assertEqual(result.status, "fail")
        self.assertIn("timed out", result.message)


class TestEnvChecks(unittest.TestCase):
    def test_required_present_and_missing(self):
        results = check_env_vars(
            [{"name": "HOME"}, {"name": "NOPE_XYZ"}],
            environ={"HOME": "/home/test"},
        )
        self.assertEqual([r.status for r in results], ["pass", "fail"])

    def test_optional_missing_warns(self):
        [result] = check_env_vars(
            [{"name": "EDITOR", "required": False}], environ={}
        )
        self.assertEqual(result.status, "warn")

    def test_warn_level_downgrades_failure(self):
        [result] = check_env_vars(
            [{"name": "TOKEN", "level": "warn"}], environ={}
        )
        self.assertEqual(result.status, "warn")

    def test_pattern_match_and_mismatch(self):
        specs = [{"name": "JAVA_HOME", "pattern": "^/"}]
        self.assertEqual(
            check_env_vars(specs, environ={"JAVA_HOME": "/opt/jdk"})[0].status,
            "pass",
        )
        self.assertEqual(
            check_env_vars(specs, environ={"JAVA_HOME": "relative"})[0].status,
            "fail",
        )


class TestPortAndDiskChecks(unittest.TestCase):
    def test_real_bound_socket_is_in_use_and_free_port_is_free(self):
        with socket.socket() as srv:
            srv.bind(("127.0.0.1", 0))
            srv.listen(1)
            bound_port = srv.getsockname()[1]
            self.assertTrue(is_port_in_use(bound_port))
        # After closing, the same port should probe as free.
        self.assertFalse(is_port_in_use(bound_port))

    def test_check_ports_expectations(self):
        probe = lambda port, host: port == 8000  # noqa: E731
        results = check_ports(
            [
                {"port": 8000, "expect": "free"},
                {"port": 8000, "expect": "in_use"},
                {"port": 3000, "expect": "free", "level": "warn"},
                {"port": 3000, "expect": "in_use", "level": "warn"},
            ],
            probe=probe,
        )
        self.assertEqual(
            [r.status for r in results], ["fail", "pass", "pass", "warn"]
        )

    def test_disk_pass_and_fail(self):
        usage = namedtuple("usage", "total used free")
        plenty = lambda p: usage(100 * 1024**3, 0, 50 * 1024**3)  # noqa: E731
        scarce = lambda p: usage(100 * 1024**3, 0, 1 * 1024**3)  # noqa: E731
        spec = {"path": ".", "min_free_gb": 5}
        self.assertEqual(check_disk(spec, disk_usage=plenty)[0].status, "pass")
        self.assertEqual(check_disk(spec, disk_usage=scarce)[0].status, "fail")
        self.assertEqual(check_disk(None), [])


class TestReport(unittest.TestCase):
    def _result(self, status):
        return CheckResult("x", "tool", status, "msg")

    def test_aggregation_and_exit_codes(self):
        self.assertEqual(Report([self._result("pass")]).exit_code(), 0)
        warn_only = Report([self._result("pass"), self._result("warn")])
        self.assertEqual(warn_only.overall, "warn")
        self.assertEqual(warn_only.exit_code(), 0)
        failing = Report([self._result("warn"), self._result("fail")])
        self.assertEqual(failing.overall, "fail")
        self.assertEqual(failing.exit_code(), 1)
        self.assertEqual(failing.counts, {"pass": 0, "warn": 1, "fail": 1})

    def test_json_and_human_format(self):
        report = Report([self._result("pass")])
        data = json.loads(report.format_json())
        self.assertEqual(data["overall"], "pass")
        self.assertEqual(data["results"][0]["name"], "x")
        self.assertIn("1 passed", report.format_human())


class TestCli(unittest.TestCase):
    def run_cli(self, argv, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(argv, **kwargs)
        return code, out.getvalue()

    def test_check_with_temp_spec_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec_path = os.path.join(tmp, "doctor.json")
            with open(spec_path, "w", encoding="utf-8") as fh:
                json.dump({
                    "tools": [{"name": "python3", "min": "3.10"}],
                    "env": [{"name": "HOME"}],
                    "path_checks": False,
                }, fh)
            code, out = self.run_cli(
                ["check", "--spec", spec_path, "--json"],
                runner=fake_runner, which=fake_which,
                environ={"HOME": tmp, "PATH": tmp},
            )
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["overall"], "pass")

    def test_check_failure_exit_1_and_spec_error_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            failing = os.path.join(tmp, "fail.json")
            with open(failing, "w", encoding="utf-8") as fh:
                json.dump({"env": [{"name": "MISSING_XYZ"}],
                           "path_checks": False}, fh)
            code, _ = self.run_cli(
                ["check", "--spec", failing], environ={"PATH": tmp}
            )
            self.assertEqual(code, 1)

            broken = os.path.join(tmp, "broken.json")
            with open(broken, "w", encoding="utf-8") as fh:
                fh.write("{oops")
            with contextlib.redirect_stderr(io.StringIO()):
                code, _ = self.run_cli(["check", "--spec", broken])
            self.assertEqual(code, 2)
            with contextlib.redirect_stderr(io.StringIO()):
                code, _ = self.run_cli(
                    ["check", "--spec", os.path.join(tmp, "absent.json")]
                )
            self.assertEqual(code, 2)

    def test_path_subcommand(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out = self.run_cli(
                ["path", "--json"], environ={"PATH": tmp}
            )
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["entries"], [tmp])

    def test_tools_subcommand(self):
        code, out = self.run_cli(
            ["tools", "python3", "git"],
            runner=fake_runner, which=fake_which,
        )
        self.assertEqual(code, 0)
        self.assertIn("3.12.4", out)
        self.assertIn("2.43.0", out)

    def test_ports_subcommand_invalid_port(self):
        with contextlib.redirect_stderr(io.StringIO()):
            code, _ = self.run_cli(["ports", "70000"])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
