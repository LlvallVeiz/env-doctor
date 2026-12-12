"""Aggregating check results into human / JSON reports and exit codes."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from .checks import FAIL, PASS, WARN, CheckResult

__all__ = ["Report"]

_ICONS = {PASS: "✓", WARN: "!", FAIL: "✗"}


@dataclass
class Report:
    results: list[CheckResult] = field(default_factory=list)

    @property
    def counts(self) -> dict[str, int]:
        counts = {PASS: 0, WARN: 0, FAIL: 0}
        for result in self.results:
            counts[result.status] = counts.get(result.status, 0) + 1
        return counts

    @property
    def overall(self) -> str:
        counts = self.counts
        if counts[FAIL]:
            return FAIL
        if counts[WARN]:
            return WARN
        return PASS

    def exit_code(self) -> int:
        """0 = ok (warnings allowed), 1 = at least one failure.

        Exit code 2 is reserved for spec/usage errors and is produced by
        the CLI before any checks run.
        """
        return 1 if self.counts[FAIL] else 0

    def to_dict(self) -> dict:
        return {
            "overall": self.overall,
            "exit_code": self.exit_code(),
            "counts": self.counts,
            "results": [r.to_dict() for r in self.results],
        }

    def format_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)

    def format_human(self) -> str:
        lines = []
        current_category = None
        for result in self.results:
            if result.category != current_category:
                current_category = result.category
                lines.append(f"\n[{current_category}]")
            lines.append(f"  {_ICONS.get(result.status, '?')} {result.message}")
        counts = self.counts
        lines.append(
            f"\n{counts[PASS]} passed, {counts[WARN]} warning(s), "
            f"{counts[FAIL]} failure(s) — overall: {self.overall}"
        )
        return "\n".join(lines).lstrip("\n")
