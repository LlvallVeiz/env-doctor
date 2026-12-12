"""Semantic-version parsing, extraction and comparison.

Only the numeric ``major.minor.patch`` core is compared.  A leading ``v``
(``v20.11.0``), a pre-release suffix (``1.2.3-beta.1``) and build metadata
(``1.2.3+build.5``) are accepted and ignored for ordering, which matches
how developer-tool version banners are normally judged against a
"minimum version" requirement.  A two-component version (``3.12``) is
treated as ``3.12.0``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import total_ordering

__all__ = [
    "SemVer",
    "parse_semver",
    "extract_version",
    "compare_versions",
    "satisfies",
]

# First dotted number in a banner.  Handles "go1.21.5", 'version "17.0.9"',
# "Python 3.12.4", "v20.11.0" and "1.8.0_391" (the _391 update is ignored).
_VERSION_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")
_STRICT_RE = re.compile(
    r"^v?(\d+)(?:\.(\d+)(?:\.(\d+))?)?(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)


@total_ordering
@dataclass(frozen=True)
class SemVer:
    """An immutable numeric version core, ordered lexicographically."""

    major: int
    minor: int = 0
    patch: int = 0

    def __post_init__(self) -> None:
        for part in (self.major, self.minor, self.patch):
            if not isinstance(part, int) or isinstance(part, bool) or part < 0:
                raise ValueError(f"version components must be non-negative ints: {self!r}")

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, SemVer):
            return NotImplemented
        return self.as_tuple() < other.as_tuple()

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"

    def as_tuple(self) -> tuple[int, int, int]:
        return (self.major, self.minor, self.patch)


def parse_semver(text: str) -> SemVer:
    """Parse ``text`` strictly as a version, raising ``ValueError`` if invalid.

    Accepts an optional ``v`` prefix, two or three numeric components, and
    optional pre-release / build suffixes (ignored).
    """
    if not isinstance(text, str):
        raise ValueError(f"version must be a string, got {type(text).__name__}")
    match = _STRICT_RE.match(text.strip())
    if not match:
        raise ValueError(f"invalid version: {text!r} (expected e.g. '1.2.3' or 'v1.2')")
    major, minor, patch = match.groups()
    return SemVer(
        int(major), int(minor) if minor else 0, int(patch) if patch else 0
    )


def extract_version(output: str | None) -> SemVer | None:
    """Extract the first dotted version number from tool banner output.

    Returns ``None`` when the output contains no ``x.y[.z]`` number.
    Examples: ``"Python 3.12.4"`` -> 3.12.4, ``"go version go1.21.5
    linux/amd64"`` -> 1.21.5, ``'openjdk version "17.0.9"'`` -> 17.0.9.
    """
    if not output:
        return None
    match = _VERSION_RE.search(output)
    if not match:
        return None
    major, minor, patch = match.groups()
    return SemVer(int(major), int(minor), int(patch) if patch else 0)


def compare_versions(a: str | SemVer, b: str | SemVer) -> int:
    """Return -1, 0 or 1 as ``a`` is older than, equal to, or newer than ``b``."""
    va = a if isinstance(a, SemVer) else parse_semver(a)
    vb = b if isinstance(b, SemVer) else parse_semver(b)
    if va < vb:
        return -1
    if va > vb:
        return 1
    return 0


def satisfies(
    version: str | SemVer,
    min_version: str | SemVer | None = None,
    max_version: str | SemVer | None = None,
) -> bool:
    """True when ``version`` is within the inclusive [min, max] range.

    Either bound may be ``None`` (unbounded on that side).
    """
    v = version if isinstance(version, SemVer) else parse_semver(version)
    if min_version is not None:
        lo = min_version if isinstance(min_version, SemVer) else parse_semver(min_version)
        if v < lo:
            return False
    if max_version is not None:
        hi = max_version if isinstance(max_version, SemVer) else parse_semver(max_version)
        if v > hi:
            return False
    return True
