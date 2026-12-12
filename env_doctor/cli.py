"""Command-line interface.

Subcommands:
  check [--spec doctor.json] [--json]   run the full spec
  path  [--json]                        analyse PATH only
  ports [PORT ...] [--json]             probe ports (default 3000 8000 8080)
  tools [NAME ...] [--json]             detect toolchains (default set)

Exit codes: 0 ok (warnings allowed), 1 failures found, 2 spec/usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from .checks import check_path_health, check_ports, check_tools, run_all_checks
from .pathcheck import analyze_path
from .report import Report
from .spec import SpecError, default_spec, load_spec

__all__ = ["main", "build_parser", "DEFAULT_TOOLS", "DEFAULT_PORTS"]

DEFAULT_TOOLS = ["python3", "node", "git", "go", "rustc", "java"]
DEFAULT_PORTS = [3000, 8000, 8080]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="env-doctor",
        description="Check that your developer environment is healthy.",
    )
    sub = parser.add_subparsers(dest="command")

    p_check = sub.add_parser("check", help="run all checks from a spec file")
    p_check.add_argument(
        "--spec", default=None,
        help="spec file (default: ./doctor.json if present, else built-in defaults)",
    )
    p_check.add_argument("--json", action="store_true", help="emit a JSON report")

    p_path = sub.add_parser("path", help="analyse PATH (duplicates, missing, shadowing)")
    p_path.add_argument("--json", action="store_true", help="emit JSON")

    p_ports = sub.add_parser("ports", help="probe whether ports are free")
    p_ports.add_argument("ports", nargs="*", type=int, metavar="PORT")
    p_ports.add_argument("--json", action="store_true", help="emit a JSON report")

    p_tools = sub.add_parser("tools", help="detect installed toolchains and versions")
    p_tools.add_argument("tools", nargs="*", metavar="NAME")
    p_tools.add_argument("--json", action="store_true", help="emit a JSON report")
    return parser


def _emit(report: Report, as_json: bool) -> int:
    print(report.format_json() if as_json else report.format_human())
    return report.exit_code()


def main(argv: list[str] | None = None, runner=None, which=None, environ=None) -> int:
    """Entry point. ``runner``/``which``/``environ`` are injectable for tests."""
    parser = build_parser()
    args = parser.parse_args(argv)
    command = args.command or "check"
    env = os.environ if environ is None else environ

    if command == "check":
        spec_path = getattr(args, "spec", None)
        try:
            if spec_path:
                spec = load_spec(spec_path)
            elif os.path.exists("doctor.json"):
                spec = load_spec("doctor.json")
            else:
                spec = default_spec()
        except SpecError as exc:
            print(f"spec error: {exc}", file=sys.stderr)
            return 2
        results = run_all_checks(spec, runner=runner, which=which, environ=env)
        return _emit(Report(results), getattr(args, "json", False))

    if command == "path":
        if args.json:
            print(json.dumps(analyze_path(environ=env), indent=2, ensure_ascii=False))
            report = Report(check_path_health(environ=env))
            return report.exit_code()
        return _emit(Report(check_path_health(environ=env)), False)

    if command == "ports":
        ports = args.ports or DEFAULT_PORTS
        for port in ports:
            if not (1 <= port <= 65535):
                print(f"error: port {port} is outside 1..65535", file=sys.stderr)
                return 2
        specs = [{"port": p, "expect": "free", "level": "fail", "host": "127.0.0.1"}
                 for p in ports]
        return _emit(Report(check_ports(specs)), args.json)

    if command == "tools":
        names = args.tools or DEFAULT_TOOLS
        specs = [{"name": n, "required": False} for n in names]
        # Optional here: a missing toolchain in a survey is a warning, and
        # the exit code stays 0 unless a present tool is broken.
        return _emit(Report(check_tools(specs, runner=runner, which=which)), args.json)

    parser.print_help()  # pragma: no cover - argparse restricts choices
    return 2
