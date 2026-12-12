"""Individual environment checks.

Every check returns a :class:`CheckResult` with status ``pass``, ``warn``
or ``fail``.  External effects are injectable for testing: the command
runner (``runner``), the executable lookup (``which``), the environment
mapping and ``disk_usage`` can all be replaced, so unit tests never need
real subprocesses (except, optionally, the local Python).
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
from dataclasses import dataclass, field

from .pathcheck import analyze_path
from .versions import extract_version, satisfies

__all__ = [
    "CheckResult",
    "TOOL_COMMANDS",
    "default_runner",
    "check_tool",
    "check_tools",
    "check_env_vars",
    "is_port_in_use",
    "check_ports",
    "check_disk",
    "check_paths",
    "check_path_health",
    "run_all_checks",
]

PASS, WARN, FAIL = "pass", "warn", "fail"

# name -> (executable, version arguments).  Tools disagree wildly here:
# `go version`, `java -version` (banner on stderr), most others `--version`.
TOOL_COMMANDS: dict[str, tuple[str, list[str]]] = {
    "python": ("python3", ["--version"]),
    "python3": ("python3", ["--version"]),
    "node": ("node", ["--version"]),
    "npm": ("npm", ["--version"]),
    "git": ("git", ["--version"]),
    "go": ("go", ["version"]),
    "rustc": ("rustc", ["--version"]),
    "cargo": ("cargo", ["--version"]),
    "java": ("java", ["-version"]),
    "javac": ("javac", ["-version"]),
    "gcc": ("gcc", ["--version"]),
    "docker": ("docker", ["--version"]),
}


@dataclass
class CheckResult:
    name: str
    category: str  # tool | env | port | disk | path
    status: str  # pass | warn | fail
    message: str
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "category": self.category,
            "status": self.status,
            "message": self.message,
            "details": self.details,
        }


def default_runner(command: list[str], timeout: float = 5.0) -> tuple[int, str]:
    """Run ``command`` and return (returncode, combined stdout+stderr).

    Raises ``OSError`` if the executable cannot be started and
    ``subprocess.TimeoutExpired`` if it exceeds ``timeout`` seconds.
    """
    proc = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=timeout,
        check=False,
    )
    return proc.returncode, proc.stdout or ""


def check_tool(tool: dict, runner=None, which=None, timeout: float = 5.0) -> CheckResult:
    """Check one tool spec: presence on PATH, version banner, min/max range."""
    runner = default_runner if runner is None else runner
    which = shutil.which if which is None else which
    name = tool["name"]
    default_cmd, default_args = TOOL_COMMANDS.get(name, (name, ["--version"]))
    command_name = tool.get("command", default_cmd)
    if "version_arg" in tool:
        args = tool["version_arg"].split()
    else:
        args = list(default_args)
    required = tool.get("required", True)
    bad_status = FAIL if required else WARN
    details: dict = {"command": command_name}

    located = which(command_name)
    if located is None:
        return CheckResult(
            name, "tool", bad_status,
            f"{name}: not found on PATH (looked for {command_name!r})", details,
        )
    details["path"] = located
    try:
        returncode, output = runner([command_name, *args], timeout=timeout)
    except subprocess.TimeoutExpired:
        return CheckResult(
            name, "tool", bad_status,
            f"{name}: version command timed out after {timeout}s", details,
        )
    except OSError as exc:
        return CheckResult(
            name, "tool", bad_status,
            f"{name}: could not run {command_name!r}: {exc}", details,
        )
    details["output"] = (output or "").strip().splitlines()[0] if output.strip() else ""
    version = extract_version(output)
    if version is None:
        return CheckResult(
            name, "tool", bad_status,
            f"{name}: could not parse a version from output {details['output']!r}",
            details,
        )
    details["version"] = str(version)
    min_v, max_v = tool.get("min"), tool.get("max")
    if min_v:
        details["min"] = min_v
    if max_v:
        details["max"] = max_v
    if not satisfies(version, min_v, max_v):
        bounds = []
        if min_v:
            bounds.append(f">= {min_v}")
        if max_v:
            bounds.append(f"<= {max_v}")
        return CheckResult(
            name, "tool", bad_status,
            f"{name}: version {version} does not satisfy {' and '.join(bounds)}",
            details,
        )
    return CheckResult(name, "tool", PASS, f"{name}: {version} ({located})", details)


def check_tools(tools: list[dict], runner=None, which=None) -> list[CheckResult]:
    return [check_tool(t, runner=runner, which=which) for t in tools]


def check_env_vars(env_specs: list[dict], environ: dict | None = None) -> list[CheckResult]:
    """Check required/optional variables and optional regex patterns."""
    env = os.environ if environ is None else environ
    results = []
    for spec in env_specs:
        name = spec["name"]
        required = spec.get("required", True)
        level = spec.get("level", "fail")
        bad_status = FAIL if (required and level == "fail") else WARN
        value = env.get(name)
        if value is None or value == "":
            if required:
                results.append(CheckResult(
                    name, "env", bad_status,
                    f"{name}: required environment variable is not set", {},
                ))
            else:
                results.append(CheckResult(
                    name, "env", WARN,
                    f"{name}: optional environment variable is not set", {},
                ))
            continue
        pattern = spec.get("pattern")
        if pattern and not re.search(pattern, value):
            results.append(CheckResult(
                name, "env", bad_status,
                f"{name}: value does not match pattern {pattern!r}",
                {"pattern": pattern},
            ))
            continue
        results.append(CheckResult(name, "env", PASS, f"{name}: set", {}))
    return results


def is_port_in_use(port: int, host: str = "127.0.0.1", timeout: float = 0.5) -> bool:
    """True when something is already bound to / listening on host:port.

    Two probes are combined: a connect test (something accepts) and a bind
    test (the address cannot be claimed, e.g. bound but not listening).
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        if sock.connect_ex((host, port)) == 0:
            return True
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
        except OSError:
            return True
    return False


def check_ports(port_specs: list[dict], probe=None) -> list[CheckResult]:
    """Check each port against its expectation ('free' by default)."""
    probe = is_port_in_use if probe is None else probe
    results = []
    for spec in port_specs:
        port, host = spec["port"], spec.get("host", "127.0.0.1")
        expect, level = spec.get("expect", "free"), spec.get("level", "fail")
        in_use = probe(port, host)
        ok = (not in_use) if expect == "free" else in_use
        state = "in use" if in_use else "free"
        if ok:
            results.append(CheckResult(
                f"port {port}", "port", PASS,
                f"port {port} ({host}): {state}, as expected",
                {"port": port, "host": host, "in_use": in_use, "expect": expect},
            ))
        else:
            results.append(CheckResult(
                f"port {port}", "port", FAIL if level == "fail" else WARN,
                f"port {port} ({host}): {state}, expected {expect.replace('_', ' ')}",
                {"port": port, "host": host, "in_use": in_use, "expect": expect},
            ))
    return results


def check_disk(disk_spec: dict | None, disk_usage=None) -> list[CheckResult]:
    """Check free space on the filesystem containing ``disk_spec['path']``."""
    if not disk_spec:
        return []
    disk_usage = shutil.disk_usage if disk_usage is None else disk_usage
    path = disk_spec.get("path", ".")
    min_free_gb = float(disk_spec.get("min_free_gb", 1))
    try:
        usage = disk_usage(path)
    except OSError as exc:
        return [CheckResult(
            "disk", "disk", FAIL,
            f"disk: cannot stat {path!r}: {exc}", {"path": path},
        )]
    free_gb = usage.free / (1024 ** 3)
    total_gb = usage.total / (1024 ** 3)
    details = {
        "path": path,
        "free_gb": round(free_gb, 2),
        "total_gb": round(total_gb, 2),
        "min_free_gb": min_free_gb,
    }
    if free_gb < min_free_gb:
        return [CheckResult(
            "disk", "disk", FAIL,
            f"disk: {free_gb:.2f} GB free on {path!r}, need at least {min_free_gb:g} GB",
            details,
        )]
    return [CheckResult(
        "disk", "disk", PASS,
        f"disk: {free_gb:.2f} GB free on {path!r} (min {min_free_gb:g} GB)", details,
    )]


def check_paths(paths: list[str]) -> list[CheckResult]:
    """Each listed path must exist (file or directory)."""
    results = []
    for path in paths:
        if os.path.exists(path):
            results.append(CheckResult(path, "path", PASS, f"{path}: exists", {}))
        else:
            results.append(CheckResult(path, "path", FAIL, f"{path}: does not exist", {}))
    return results


def check_path_health(environ: dict | None = None) -> list[CheckResult]:
    """PATH hygiene: duplicates/missing dirs warn, shadowing warns."""
    analysis = analyze_path(environ=environ)
    results = []
    entries = analysis["entries"]
    if not entries:
        return [CheckResult("PATH", "path", FAIL, "PATH is empty or unset", analysis)]
    results.append(CheckResult(
        "PATH entries", "path", PASS,
        f"PATH: {len(entries)} entr{'y' if len(entries) == 1 else 'ies'}", analysis,
    ))
    if analysis["duplicates"]:
        results.append(CheckResult(
            "PATH duplicates", "path", WARN,
            "PATH duplicates: " + ", ".join(analysis["duplicates"]), {},
        ))
    if analysis["missing"]:
        results.append(CheckResult(
            "PATH missing dirs", "path", WARN,
            "PATH entries that do not exist: " + ", ".join(analysis["missing"]), {},
        ))
    if analysis["non_writable"]:
        results.append(CheckResult(
            "PATH non-writable dirs", "path", WARN,
            "PATH entries not writable: " + ", ".join(analysis["non_writable"]), {},
        ))
    if analysis["shadowing"]:
        names = ", ".join(sorted(analysis["shadowing"])[:10])
        results.append(CheckResult(
            "PATH shadowing", "path", WARN,
            f"{len(analysis['shadowing'])} executable name(s) shadowed "
            f"by multiple PATH dirs: {names}",
            {
                "shadowed_count": len(analysis["shadowing"]),
                # Cap the detail map; `path --json` has the full analysis.
                "shadowing": dict(list(analysis["shadowing"].items())[:25]),
            },
        ))
    return results


def run_all_checks(
    spec: dict,
    runner=None,
    which=None,
    environ: dict | None = None,
    probe=None,
    disk_usage=None,
) -> list[CheckResult]:
    """Run every check described by a validated spec, in a stable order."""
    results: list[CheckResult] = []
    results += check_tools(spec.get("tools", []), runner=runner, which=which)
    results += check_env_vars(spec.get("env", []), environ=environ)
    results += check_ports(spec.get("ports", []), probe=probe)
    results += check_paths(spec.get("paths", []))
    if spec.get("path_checks", True):
        results += check_path_health(environ=environ)
    results += check_disk(spec.get("disk"), disk_usage=disk_usage)
    return results
