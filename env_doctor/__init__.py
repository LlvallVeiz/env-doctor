"""env-doctor: a developer-environment checker (stdlib only)."""

from .checks import CheckResult, run_all_checks
from .report import Report
from .spec import SpecError, load_spec, validate_spec
from .versions import SemVer, extract_version, parse_semver, satisfies

__version__ = "0.1.0"

__all__ = [
    "CheckResult",
    "Report",
    "SemVer",
    "SpecError",
    "__version__",
    "extract_version",
    "load_spec",
    "parse_semver",
    "run_all_checks",
    "satisfies",
    "validate_spec",
]
