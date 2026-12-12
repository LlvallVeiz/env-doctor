"""Loading and validation of the ``doctor.json`` spec file.

A spec describes what a healthy environment looks like::

    {
      "tools": [{"name": "python3", "min": "3.10", "max": "3.13.99"},
                {"name": "git", "min": "2.30", "required": true}],
      "env":   [{"name": "HOME", "required": true},
                {"name": "EDITOR", "required": false, "level": "warn"},
                {"name": "JAVA_HOME", "pattern": "^/.*", "level": "warn"}],
      "ports": [{"port": 8000, "expect": "free"}, 3000],
      "paths": ["/usr/local/bin"],
      "disk":  {"path": ".", "min_free_gb": 5},
      "path_checks": true
    }

Validation is strict about types and values and raises :class:`SpecError`
with a message naming the offending field, so the CLI can exit with code 2
instead of guessing.
"""

from __future__ import annotations

import json
import re

from .versions import parse_semver

__all__ = ["SpecError", "validate_spec", "load_spec", "default_spec"]


class SpecError(ValueError):
    """Raised when a spec file is unreadable or invalid (CLI exit code 2)."""


_TOP_KEYS = {"tools", "env", "env_vars", "ports", "paths", "disk", "path_checks"}
_TOOL_KEYS = {"name", "command", "version_arg", "min", "max", "required"}
_ENV_KEYS = {"name", "required", "pattern", "level"}
_PORT_KEYS = {"port", "expect", "level", "host"}
_DISK_KEYS = {"path", "min_free_gb"}


def _fail(msg: str) -> None:
    raise SpecError(msg)


def _check_keys(obj: dict, allowed: set, where: str) -> None:
    unknown = set(obj) - allowed
    if unknown:
        _fail(f"{where}: unknown key(s) {sorted(unknown)} (allowed: {sorted(allowed)})")


def _validate_tools(raw: object) -> list[dict]:
    if not isinstance(raw, list):
        _fail("'tools' must be a list")
    tools = []
    for i, item in enumerate(raw):
        where = f"tools[{i}]"
        if not isinstance(item, dict):
            _fail(f"{where} must be an object")
        _check_keys(item, _TOOL_KEYS, where)
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            _fail(f"{where}.name is required and must be a non-empty string")
        tool = {"name": name, "required": bool(item.get("required", True))}
        for key in ("command", "version_arg"):
            if key in item:
                if not isinstance(item[key], str) or not item[key]:
                    _fail(f"{where}.{key} must be a non-empty string")
                tool[key] = item[key]
        parsed = {}
        for key in ("min", "max"):
            if key in item and item[key] is not None:
                try:
                    parsed[key] = parse_semver(item[key])
                except ValueError as exc:
                    _fail(f"{where}.{key}: {exc}")
                tool[key] = str(parsed[key])
        if "min" in parsed and "max" in parsed and parsed["min"] > parsed["max"]:
            _fail(f"{where}: min ({tool['min']}) is greater than max ({tool['max']})")
        tools.append(tool)
    return tools


def _validate_env(raw: object) -> list[dict]:
    if not isinstance(raw, list):
        _fail("'env' must be a list")
    env = []
    for i, item in enumerate(raw):
        where = f"env[{i}]"
        if isinstance(item, str):  # shorthand: "HOME" means required
            item = {"name": item}
        if not isinstance(item, dict):
            _fail(f"{where} must be an object or a string")
        _check_keys(item, _ENV_KEYS, where)
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            _fail(f"{where}.name is required and must be a non-empty string")
        level = item.get("level", "fail")
        if level not in ("fail", "warn"):
            _fail(f"{where}.level must be 'fail' or 'warn', got {level!r}")
        entry = {"name": name, "required": bool(item.get("required", True)), "level": level}
        if "pattern" in item and item["pattern"] is not None:
            if not isinstance(item["pattern"], str):
                _fail(f"{where}.pattern must be a string")
            try:
                re.compile(item["pattern"])
            except re.error as exc:
                _fail(f"{where}.pattern is not a valid regex: {exc}")
            entry["pattern"] = item["pattern"]
        env.append(entry)
    return env


def _validate_ports(raw: object) -> list[dict]:
    if not isinstance(raw, list):
        _fail("'ports' must be a list")
    ports = []
    for i, item in enumerate(raw):
        where = f"ports[{i}]"
        if isinstance(item, int) and not isinstance(item, bool):
            item = {"port": item}
        if not isinstance(item, dict):
            _fail(f"{where} must be an integer or an object")
        _check_keys(item, _PORT_KEYS, where)
        port = item.get("port")
        if not isinstance(port, int) or isinstance(port, bool) or not (1 <= port <= 65535):
            _fail(f"{where}.port must be an integer in 1..65535, got {port!r}")
        expect = item.get("expect", "free")
        if expect not in ("free", "in_use"):
            _fail(f"{where}.expect must be 'free' or 'in_use', got {expect!r}")
        level = item.get("level", "fail")
        if level not in ("fail", "warn"):
            _fail(f"{where}.level must be 'fail' or 'warn', got {level!r}")
        host = item.get("host", "127.0.0.1")
        if not isinstance(host, str) or not host:
            _fail(f"{where}.host must be a non-empty string")
        ports.append({"port": port, "expect": expect, "level": level, "host": host})
    return ports


def _validate_disk(raw: object) -> dict | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        _fail("'disk' must be an object")
    _check_keys(raw, _DISK_KEYS, "disk")
    path = raw.get("path", ".")
    if not isinstance(path, str) or not path:
        _fail("disk.path must be a non-empty string")
    min_free = raw.get("min_free_gb", 1)
    if isinstance(min_free, bool) or not isinstance(min_free, (int, float)) or min_free < 0:
        _fail(f"disk.min_free_gb must be a number >= 0, got {min_free!r}")
    return {"path": path, "min_free_gb": float(min_free)}


def validate_spec(data: object) -> dict:
    """Validate raw parsed JSON and return a normalised spec dict."""
    if not isinstance(data, dict):
        _fail("spec must be a JSON object at the top level")
    _check_keys(data, _TOP_KEYS, "spec")
    if "env" in data and "env_vars" in data:
        _fail("spec: use only one of 'env' and 'env_vars'")
    paths_raw = data.get("paths", [])
    if not isinstance(paths_raw, list) or not all(
        isinstance(p, str) and p for p in paths_raw
    ):
        _fail("'paths' must be a list of non-empty strings")
    path_checks = data.get("path_checks", True)
    if not isinstance(path_checks, bool):
        _fail("'path_checks' must be true or false")
    return {
        "tools": _validate_tools(data.get("tools", [])),
        "env": _validate_env(data.get("env", data.get("env_vars", []))),
        "ports": _validate_ports(data.get("ports", [])),
        "paths": list(paths_raw),
        "disk": _validate_disk(data.get("disk")),
        "path_checks": path_checks,
    }


def load_spec(path: str) -> dict:
    """Read, parse and validate a spec file; raise SpecError on any problem."""
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as exc:
        raise SpecError(f"cannot read spec file {path!r}: {exc.strerror or exc}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SpecError(f"spec file {path!r} is not valid JSON: {exc}") from exc
    return validate_spec(data)


def default_spec() -> dict:
    """A sensible starter spec used when no doctor.json is present."""
    return validate_spec(
        {
            "tools": [
                {"name": "python3", "min": "3.9"},
                {"name": "git", "min": "2.30"},
                {"name": "node", "required": False},
            ],
            "env": [{"name": "HOME"}, {"name": "PATH"}],
            "ports": [],
            "disk": {"path": ".", "min_free_gb": 1},
            "path_checks": True,
        }
    )
