# env-doctor

A developer-environment checker CLI, written from scratch in pure
Python 3.12 standard library — no third-party dependencies.

It answers "is this machine set up correctly for this project?" by checking,
from a declarative JSON spec:

- **Toolchains** — python/node/git/go/rustc/java/… are located on `PATH`
  (`shutil.which`), run with a timeout, and their version banners are parsed
  (each tool has its own banner shape: `Python 3.12.4`, `v20.11.0`,
  `git version 2.43.0`, `go version go1.21.5 …`, `rustc 1.75.0 (…)`,
  `openjdk version "17.0.9"`) and compared against inclusive min/max ranges.
- **PATH health** — duplicate entries, entries that don't exist,
  non-writable entries, and *shadowing* (the same executable name provided
  by several PATH directories; only the first is reachable).
- **Environment variables** — required/optional, optional regex pattern,
  `warn` vs `fail` severity.
- **Ports** — probe whether a localhost port is free or in use (connect
  test + bind test), against an expected state.
- **Paths** — files/directories that must exist.
- **Disk space** — minimum free GB on a filesystem (`shutil.disk_usage`).

Every check reports `pass`, `warn` or `fail`. Reports come in a human
format or JSON (for CI / scripting).

## Usage

Run it as a module from the project root (no installation needed):

```bash
python3 -m env_doctor check                 # uses ./doctor.json if present,
                                            # else built-in defaults
python3 -m env_doctor check --spec doctor.json
python3 -m env_doctor check --spec doctor.json --json
python3 -m env_doctor path                  # PATH analysis only
python3 -m env_doctor path --json
python3 -m env_doctor ports                 # probe 3000, 8000, 8080
python3 -m env_doctor ports 5432 6379       # probe specific ports
python3 -m env_doctor tools                 # python3 node git go rustc java
python3 -m env_doctor tools python3 git     # specific toolchains
```

Example human output:

```text
[tool]
  ✓ python3: 3.12.3 (/usr/bin/python3)
  ✓ git: 2.43.0 (/usr/bin/git)
  ! node: not found on PATH (looked for 'node')
[env]
  ✓ HOME: set
  ! EDITOR: optional environment variable is not set
[disk]
  ✓ disk: 812.44 GB free on '.' (min 1 GB)
[path]
  ✓ PATH: 12 entries
  ! PATH duplicates: /usr/local/bin

5 passed, 3 warning(s), 0 failure(s) — overall: warn
```

### Exit codes

| Code | Meaning                                             |
|------|-----------------------------------------------------|
| 0    | OK — everything passed, or only warnings            |
| 1    | At least one check failed                           |
| 2    | Spec/usage error (bad JSON, invalid field, bad port)|

This makes it CI-friendly: `python3 -m env_doctor check --spec doctor.json`
fails the job when the environment doesn't meet the spec, and a malformed
spec is distinguishable (2) from a genuinely unhealthy environment (1).

## Spec format (`doctor.json`)

All keys are optional. Unknown keys are rejected with a clear error so
typos don't silently disable checks. A ready-to-edit example ships in
[`doctor.json`](doctor.json).

```json
{
  "tools": [
    {"name": "python3", "min": "3.10", "max": "3.13.99"},
    {"name": "node", "min": "18", "required": false},
    {"name": "mytool", "command": "mytool-cli", "version_arg": "version"}
  ],
  "env": [
    {"name": "HOME", "required": true},
    {"name": "EDITOR", "required": false, "level": "warn"},
    {"name": "JAVA_HOME", "pattern": "^/", "level": "warn"}
  ],
  "ports": [
    {"port": 8000, "expect": "free", "level": "warn"},
    3000
  ],
  "paths": [".", "/usr/local/bin"],
  "disk": {"path": ".", "min_free_gb": 5},
  "path_checks": true
}
```

### `tools[]`

| Field         | Meaning                                                                 |
|---------------|-------------------------------------------------------------------------|
| `name`        | Tool name (required). Known names (`python3`, `node`, `git`, `go`, `rustc`, `cargo`, `java`, `javac`, `gcc`, `docker`, `npm`) know their version command automatically. |
| `command`     | Executable to look up, if different from `name`.                        |
| `version_arg` | Arguments for the version banner (default: per-tool, else `--version`; `go` → `version`, `java` → `-version`). |
| `min` / `max` | Inclusive version bounds. `v`-prefix, 1–3 components (`"18"`, `"3.10"`, `"3.12.4"`) and pre-release/build suffixes are accepted; only the numeric core is compared. |
| `required`    | Default `true`. A missing/out-of-range optional tool is a warning, not a failure. |

### `env[]` (alias: `env_vars`)

A plain string (`"HOME"`) is shorthand for a required variable. Fields:
`name` (required), `required` (default `true`), `pattern` (regex the value
must match), `level` (`"fail"` default, or `"warn"` to downgrade problems
to warnings). Optional variables that are unset produce warnings.

### `ports[]`

An integer is shorthand for `{"port": N, "expect": "free"}`. Fields:
`port` (1–65535), `expect` (`"free"` default, or `"in_use"` for services
that should already be running), `level` (`"fail"`/`"warn"`), `host`
(default `127.0.0.1`).

### `paths[]`, `disk`, `path_checks`

- `paths`: paths that must exist.
- `disk`: `{"path": ".", "min_free_gb": 5}` — free-space floor (GiB) on
  the filesystem containing `path`.
- `path_checks`: set `false` to skip the PATH hygiene checks.

## Design notes

- **Dependency injection for testability.** The command runner, the
  `which` lookup, the environment mapping, the port probe and
  `disk_usage` are all injectable parameters (`check_tool(..., runner=…,
  which=…)`), so the unit tests exercise every branch without real
  subprocesses. The one exception is a real-socket port probe test.
- **Timeouts everywhere.** Version commands run with a 5 s timeout; a hung
  tool is a failed check, not a hung doctor.
- **Version extraction** takes the first dotted number in the banner,
  which handles all common shapes including `go1.21.5`, quoted Java
  versions and legacy `1.8.0_391`. Comparison uses the numeric
  `major.minor.patch` core only; pre-release suffixes are ignored, which
  matches "at least version X" requirements in practice.

## Project structure

```text
env-doctor/
├── doctor.json              # example spec
├── env_doctor/
│   ├── __init__.py          # public API re-exports
│   ├── __main__.py          # python3 -m env_doctor
│   ├── versions.py          # SemVer parse/extract/compare/satisfies
│   ├── pathcheck.py         # PATH duplicates/missing/non-writable/shadowing
│   ├── spec.py              # doctor.json loading + strict validation
│   ├── checks.py            # tool/env/port/disk/path checks (injectable)
│   ├── report.py            # aggregation, human/JSON reports, exit codes
│   └── cli.py               # argparse CLI: check / path / ports / tools
└── tests/
    ├── test_versions.py         # semver + banner extraction samples
    ├── test_pathcheck_spec.py   # PATH on synthetic dirs, spec validation
    └── test_checks_cli.py       # checks with fakes, real-socket port, CLI
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

55 tests, standard library only (`unittest`, no pytest), covering semver
parsing/comparison, version extraction from real python/node/git/go/rustc/
java banner strings, PATH duplicate/missing/shadowing analysis on
synthetic temp directories, env-var pass/fail/warn, a port probe against a
real bound socket vs. a free port, spec-validation errors, report
aggregation/exit codes, and CLI smoke tests (`check` with a temp spec,
`path`, `tools`, invalid ports).
