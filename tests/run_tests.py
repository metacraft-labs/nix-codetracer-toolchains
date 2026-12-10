"""Run this repository's test scripts and print one result line per test.

CI calls this from the `tests` job of .github/workflows/ci.yml. Each test is a
standalone script in tests/ that runs against the real flake (`nix eval`,
`nix build`, a real `nimble install`); none of them can be a sandboxed flake
check, because they call nix themselves. TESTS below is the registry: a
tests/check_*.py that is not registered here is reported by
check_tests_are_scheduled.py, so a new script cannot be added without CI
running it.

Usage:
  python3 tests/run_tests.py            # every registered test
  python3 tests/run_tests.py NAME...    # only the named tests

Prints `PASS <name>` or `FAIL <name>` per test, the output of each failing
test, and a final
`TEST-COUNTS: executed=N passed=N failed=N skipped=0` line, the counter form
the CI test-coverage audit reads. Exits 1 when any test fails, 2 on usage
errors.
"""

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS_DIR = ROOT / "tests"

# Heavy builds run under a RunQuota lease when the host has one: the bridge
# runs `runquota run -- CMD`, whose nix adapter adds `--max-jobs 1 --cores N`
# from the grant, and runs CMD unchanged where RunQuota is absent (as in CI
# today). RQ= turns it off. See scripts/runquota-bridge.sh and
# tests/test_runquota_bridge.sh.
RQ_BRIDGE = [str(ROOT / "scripts" / "runquota-bridge.sh"), "run", "--"]


def nimble_binary():
    """Build the flake's patched nimble for this host and return its path."""
    result = subprocess.run(
        [*RQ_BRIDGE, "nix", "build", "--no-link", "--print-out-paths", f"{ROOT}#nimble"],
        capture_output=True,
        text=True,
    )
    if result.returncode:
        raise RuntimeError(f"nix build .#nimble failed:\n{result.stderr}")
    return str(Path(result.stdout.strip().splitlines()[-1]) / "bin" / "nimble")


# name -> (script, function returning the script's extra arguments).
# The Nix-evaluating checks evaluate every declared system from any host, so CI
# runs them once, on x86_64-linux; nimble-git-env exercises the nimble built
# for the host it runs on, so CI runs it on every build system.
TESTS = {
    "tests-are-scheduled": ("check_tests_are_scheduled.py", lambda: []),
    "ada-systems": ("check_ada_systems.py", lambda: []),
    "gnat-host-generator-binding": ("check_gnat_host_generator_binding.py", lambda: []),
    "ci-package-inventory": ("check_ci_package_inventory.py", lambda: []),
    "nimble-git-env": ("check_nimble_git_env.py", lambda: [nimble_binary()]),
    "flake-evaluates-with-oldest-nix": ("check_flake_evaluates_with_oldest_nix.py", lambda: []),
}


def run(name):
    """Run one registered test. Return (passed, combined output)."""
    script, arguments = TESTS[name]
    try:
        argv = [sys.executable, str(TESTS_DIR / script), *arguments()]
    except Exception as error:  # a failed prerequisite build fails the test
        return False, f"could not prepare the test: {error}"
    result = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True)
    return result.returncode == 0, result.stdout + result.stderr


def main(argv):
    names = argv[1:] or list(TESTS)
    unknown = [name for name in names if name not in TESTS]
    if unknown:
        print(f"unknown test(s): {', '.join(unknown)}; known: {', '.join(TESTS)}", file=sys.stderr)
        return 2
    failed = []
    for name in names:
        started = time.monotonic()
        passed, output = run(name)
        elapsed = time.monotonic() - started
        print(f"{'PASS' if passed else 'FAIL'} {name} ({elapsed:.1f}s)", flush=True)
        if not passed:
            failed.append(name)
            print("".join(f"    {line}\n" for line in output.splitlines()), end="", flush=True)
    print(
        f"TEST-COUNTS: executed={len(names)} passed={len(names) - len(failed)} "
        f"failed={len(failed)} skipped=0"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
