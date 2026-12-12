"""Analysis of the ``PATH`` environment variable.

Finds duplicate entries, entries that do not exist, entries that are not
writable by the current user, and *shadowing*: the same executable name
provided by more than one PATH directory (the first one wins, later ones
are silently unreachable).
"""

from __future__ import annotations

import os
from collections import Counter, OrderedDict

__all__ = [
    "split_path",
    "find_duplicates",
    "find_missing",
    "find_non_writable",
    "find_shadowing",
    "analyze_path",
]


def split_path(path_str: str | None, pathsep: str = os.pathsep) -> list[str]:
    """Split a PATH string into entries, dropping empty components."""
    if not path_str:
        return []
    return [entry for entry in path_str.split(pathsep) if entry != ""]


def find_duplicates(entries: list[str]) -> list[str]:
    """Entries appearing more than once, in first-seen order."""
    counts = Counter(entries)
    seen: OrderedDict[str, None] = OrderedDict()
    for entry in entries:
        if counts[entry] > 1:
            seen.setdefault(entry, None)
    return list(seen)


def find_missing(entries: list[str]) -> list[str]:
    """Unique entries that are not existing directories, in order."""
    result: list[str] = []
    for entry in dict.fromkeys(entries):
        if not os.path.isdir(entry):
            result.append(entry)
    return result


def find_non_writable(entries: list[str]) -> list[str]:
    """Unique existing directories not writable by the current user."""
    result: list[str] = []
    for entry in dict.fromkeys(entries):
        if os.path.isdir(entry) and not os.access(entry, os.W_OK):
            result.append(entry)
    return result


def _executable_names(directory: str) -> list[str]:
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    result = []
    for name in names:
        full = os.path.join(directory, name)
        if os.path.isfile(full) and os.access(full, os.X_OK):
            result.append(name)
    return result


def find_shadowing(
    entries: list[str], names: list[str] | None = None
) -> dict[str, list[str]]:
    """Map executable name -> list of full paths, for names found 2+ times.

    When ``names`` is given, only those names are considered and a plain
    file with that name counts even without the executable bit (useful for
    checking specific tools).  Otherwise every executable file in each
    existing PATH directory is scanned.  Duplicate PATH entries are
    de-duplicated first so a repeated directory does not shadow itself.
    """
    unique_entries = [e for e in dict.fromkeys(entries) if os.path.isdir(e)]
    found: dict[str, list[str]] = {}
    if names is not None:
        for name in names:
            paths = [
                os.path.join(entry, name)
                for entry in unique_entries
                if os.path.isfile(os.path.join(entry, name))
            ]
            if len(paths) > 1:
                found[name] = paths
        return found
    for entry in unique_entries:
        for name in _executable_names(entry):
            found.setdefault(name, []).append(os.path.join(entry, name))
    return {name: paths for name, paths in sorted(found.items()) if len(paths) > 1}


def analyze_path(
    path_str: str | None = None,
    environ: dict | None = None,
    pathsep: str = os.pathsep,
    names: list[str] | None = None,
) -> dict:
    """Full PATH analysis as a plain (JSON-serialisable) dict."""
    if path_str is None:
        env = os.environ if environ is None else environ
        path_str = env.get("PATH", "")
    entries = split_path(path_str, pathsep)
    return {
        "entries": entries,
        "duplicates": find_duplicates(entries),
        "missing": find_missing(entries),
        "non_writable": find_non_writable(entries),
        "shadowing": find_shadowing(entries, names),
    }
