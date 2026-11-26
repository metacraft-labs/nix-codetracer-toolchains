"""Check that CI runs every test script in tests/.

The repository's tests are standalone Python scripts that call nix themselves,
so the flake-checks matrix (which builds `checks = config.packages`) never runs
them. Until 2026-11 no workflow ran any of them either, so the regression test
for the aarch64-linux GNAT evaluation failure could break while CI stayed
green: the matrix only evaluates x86_64-linux and aarch64-darwin.

This check reads the real repository files, no mocks:

- every tests/check_*.py is registered in run_tests.py's TESTS;
- a workflow that runs on pushes to and pull requests into `dev` has a step
  whose command runs `tests/run_tests.py` with no test names, i.e. every
  registered test.

Exits 0 when both hold and 1 with one line per finding otherwise.
"""

import re
import sys
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent
WORKFLOWS = ROOT / ".github" / "workflows"

sys.dont_write_bytecode = True  # keep tests/ free of __pycache__
sys.path.insert(0, str(TESTS_DIR))
import run_tests  # noqa: E402  (imported from the directory this file is in)

# A command line that runs the runner with no test-name arguments. A YAML
# comment line does not count: a commented-out step runs nothing.
RUN_ALL = re.compile(r"^(?![ \t]*#).*\btests/run_tests\.py\s*(?:#.*)?$", re.M)


def unregistered_scripts():
    registered = {script for script, _ in run_tests.TESTS.values()}
    return sorted(p.name for p in TESTS_DIR.glob("check_*.py") if p.name not in registered)


def trigger_block(text):
    """The workflow's top-level `on:` block, as text."""
    match = re.search(r"^on:\s*\n((?:[ \t]+.*\n|\s*\n)*)", text, re.M)
    return match.group(1) if match else ""


def runs_on_dev(text, event):
    """True when the `on:` block lists `dev` under the given event's branches."""
    block = trigger_block(text)
    match = re.search(rf"^(\s+){event}:\s*\n((?:\1\s+.*\n)*)", block, re.M)
    return bool(match) and re.search(r"^\s*-\s*['\"]?dev['\"]?\s*$", match.group(2), re.M) is not None


def scheduling_workflows():
    found = []
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        text = path.read_text()
        if RUN_ALL.search(text) and runs_on_dev(text, "push") and runs_on_dev(text, "pull_request"):
            found.append(path.name)
    return found


def main():
    failures = [
        f"tests/{name} is not registered in tests/run_tests.py TESTS, so CI does not run it"
        for name in unregistered_scripts()
    ]
    workflows = scheduling_workflows()
    if not workflows:
        failures.append(
            "no workflow in .github/workflows runs `tests/run_tests.py` (all tests) "
            "on pushes to and pull requests into dev"
        )
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    print(f"OK: {len(run_tests.TESTS)} registered tests, run by {', '.join(workflows)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
