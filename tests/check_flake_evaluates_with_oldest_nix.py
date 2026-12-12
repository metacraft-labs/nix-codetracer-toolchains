"""Check that the oldest Nix that consumes this flake can read and lock it.

Consumers reach this flake with an older Nix than the fleet's. Reprobuild's
develop mode substitutes sibling checkouts for a consumer's flake inputs
(codetracer and codetracer-trace-format-nim both take this flake as
`codetracer-toolchains`), and the Nix it provisions for that is its stdlib's
`package nix`: nixpkgs `nixVersions.nix_2_28` (2.28.5). Because the input is
substituted, that Nix locks this flake's inputs again instead of reusing the
consumer's lock.

Nix 2.28.5 cannot read an input override two or more inputs deep
(`a.inputs.b.inputs.c.follows`): it resolves the middle input from the flake
registry and fails with "cannot find flake 'flake:<name>' in the flake
registries". Nix 2.34 reads it, so nothing on the fleet notices. It happened
here through devops-modules: up to its commit e03e550 that flake declared
`reprobuild.inputs.nixos-modules.inputs.microvm.inputs.spectrum.follows`, and
a nested `repro exec` in codetracer's dev shell failed on it. Reprobuild
(630863ad0a) and codetracer-trace-format-nim made the same mistake.

Cases, all against the real flake and the real Nix 2.28.5:

1. Nix 2.28.5 reads the committed lock without updating it.
2. Nix 2.28.5 locks a consumer flake that takes this checkout as an input,
    the path that failed.
3. No node of flake.lock is spectrum or comes from spectrum-os.org, which
    stopped answering on 2026-11-19 and breaks `nix flake archive`.

The floor is reprobuild's stdlib selector (CanonicalNixpkgsRev in
libs/repro_dsl_stdlib/src/repro_dsl_stdlib/nixpkgs_pin.nim and the
`nixPackage` in packages/nix.nim). Move the three constants below when
reprobuild moves it. Not offline: the first run substitutes that Nix and the
inputs. Exits 0 when every case passes and 1 otherwise.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FLOOR_NIXPKGS_REV = "addf7cf5f383a3101ecfba091b98d0a1263dc9b8"
FLOOR_NIXPKGS_NAR_HASH = "sha256-hM20uyap1a0M9d344I692r+ik4gTMyj60cQWO+hAYP8="
FLOOR_NIX_ATTR = "nixVersions.nix_2_28"

FEATURES = ["--extra-experimental-features", "nix-command flakes"]


def floor_nix():
    """Build the floor Nix and return the path of its `nix` executable."""
    ref = f"github:NixOS/nixpkgs/{FLOOR_NIXPKGS_REV}?narHash={FLOOR_NIXPKGS_NAR_HASH}#{FLOOR_NIX_ATTR}"
    result = subprocess.run(
        ["nix", *FEATURES, "build", "--no-link", "--print-out-paths", ref],
        capture_output=True,
        text=True,
    )
    if result.returncode:
        raise RuntimeError(f"could not build {FLOOR_NIX_ATTR} at nixpkgs {FLOOR_NIXPKGS_REV}:\n{result.stderr}")
    for out_path in result.stdout.split():  # the package has several outputs
        candidate = Path(out_path) / "bin" / "nix"
        if candidate.is_file():
            return str(candidate)
    raise RuntimeError(f"no output of {FLOOR_NIX_ATTR} has bin/nix: {result.stdout.split()}")


def run(argv, cwd):
    result = subprocess.run(argv, cwd=cwd, capture_output=True, text=True)
    return result.returncode == 0, result.stdout + result.stderr


def spectrum_nodes(lock_path):
    nodes = json.loads(lock_path.read_text())["nodes"]
    return sorted(
        name
        for name, node in nodes.items()
        if name == "spectrum"
        or name.startswith("spectrum_")
        or "spectrum-os.org" in json.dumps([node.get("original", {}), node.get("locked", {})])
    )


def main():
    try:
        nix = floor_nix()
    except RuntimeError as error:
        print(f"FAIL: {error}")
        return 1
    version = subprocess.run([nix, "--version"], capture_output=True, text=True).stdout.strip()
    findings = []

    ok, output = run([nix, *FEATURES, "flake", "lock", "--no-update-lock-file", str(ROOT)], ROOT)
    if not ok:
        findings.append(f"{version} cannot read flake.lock without updating it:\n{output}")

    with tempfile.TemporaryDirectory() as scratch:
        consumer = Path(scratch)
        # `git+file` takes the working tree, so uncommitted edits are tested.
        (consumer / "flake.nix").write_text(
            "{\n"
            f'  inputs.codetracer-toolchains.url = "git+file://{ROOT}";\n'
            "  outputs = { codetracer-toolchains, ... }: {\n"
            "    inputNames = builtins.attrNames codetracer-toolchains.inputs;\n"
            "  };\n"
            "}\n"
        )
        ok, output = run([nix, *FEATURES, "eval", "--no-write-lock-file", "--json", ".#inputNames"], consumer)
        if not ok:
            findings.append(f"{version} cannot lock a consumer that takes this checkout as an input:\n{output}")

    bad = spectrum_nodes(ROOT / "flake.lock")
    if bad:
        findings.append(f"flake.lock locks spectrum ({', '.join(bad)}), which nix flake archive fetches from spectrum-os.org")

    for finding in findings:
        print(f"FAIL: {finding}")
    if findings:
        print(f"Express input overrides in a form {version} reads (none two or more inputs deep).")
        return 1
    print(f"ok: {version} reads flake.lock and locks a consumer of this checkout; no spectrum node")
    return 0


if __name__ == "__main__":
    sys.exit(main())
