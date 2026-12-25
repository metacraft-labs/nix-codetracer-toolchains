"""Check that Apple Silicon GNAT refuses a Darwin patch it cannot compose.

On aarch64-darwin, languages/ada/default.nix replaces nixpkgs'
gcc-13-darwin-aarch64-support.patch with a copy whose context agrees with the
GNAT install-name patch applied before it. It selects the patch by its
fixed-output store path and checks the selected file's sha256. Exactly one
selected patch with the pinned content is accepted. Anything else must refuse
at evaluation, and must not build GCC with nixpkgs' patch left as it is.

A changed upstream patch gets a new store path, so it shows up as zero selected
patches, never as a content mismatch. That is the case this check exists for:
the selection count was checked only where the selected patch was replaced,
so with no selected patch the check never ran and the compiler evaluated with
nixpkgs' patch unchanged. Against that tree the `removed` and `changed` cases
below evaluate instead of refusing.

Each case evaluates the Apple Silicon `gnat` drvPath through the flake's
`overlays.toolchains`, over the flake's pinned nixpkgs, with one more overlay
that edits the patch list nixpkgs gives GCC 13. Nothing is built: evaluation
only reads the pinned patch, which is substituted. Cases:

- unchanged: the pinned patch list evaluates to the same drvPath as
  packages.aarch64-darwin.gnat, so the harness itself changes nothing;
- removed: the Darwin patch is dropped, and evaluation refuses, reporting
  `found 0`;
- changed: it is replaced by a same-named patch with other content, so a new
  store path, and evaluation refuses, reporting `found 0`;
- duplicated: it is listed twice, and evaluation refuses;
- wrong-content: a file with the pinned name but other content takes its place,
  and evaluation refuses on the sha256 of nixpkgs' patch.

Exits 0 when every case holds and 1 with one line per finding otherwise.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PATCH_NAME = "gcc-13-darwin-aarch64-support.patch"

# Placeholders: @FLAKE@ and @CASE@ are JSON strings and @FIXTURE@ is a JSON
# string or null, each a valid Nix literal.
EXPRESSION = """
let
  flake = builtins.getFlake @FLAKE@;
  lib = flake.inputs.nixpkgs.lib;
  case = @CASE@;
  isDarwinPatch = patch: lib.hasSuffix "-@PATCH_NAME@" (baseNameOf (toString patch));
  edits = {
    unchanged = patches: patches;
    removed = builtins.filter (patch: !isDarwinPatch patch);
    changed = map (
      patch: if isDarwinPatch patch then builtins.toFile "@PATCH_NAME@" "changed upstream\\n" else patch
    );
    duplicated = patches: patches ++ builtins.filter isDarwinPatch patches;
    wrong-content = map (patch: if isDarwinPatch patch then @FIXTURE@ else patch);
  };
  pkgs = import flake.inputs.nixpkgs {
    system = "aarch64-darwin";
    overlays = [
      (final: prev: {
        gcc13 = prev.gcc13.override {
          cc = prev.gcc13.cc.overrideAttrs (old: {
            patches = edits.${case} old.patches;
            # passthru stays out of the derivation, so the drvPath is unchanged.
            passthru = (old.passthru or { }) // {
              nixpkgsDarwinPatches = map (patch: {
                name = baseNameOf (toString patch);
                sha256 = builtins.hashFile "sha256" patch;
              }) (builtins.filter isDarwinPatch old.patches);
            };
          });
        };
      })
      flake.overlays.toolchains
    ];
  };
  gnat = pkgs.codetracer-toolchains.ada.gnat;
in
if case == "unchanged" then
  {
    inherit (gnat) drvPath;
    flakeDrvPath = flake.packages.aarch64-darwin.gnat.drvPath;
    inherit (gnat.cc) nixpkgsDarwinPatches;
  }
else
  gnat.drvPath
"""


def evaluate(case, fixture=None):
    """Evaluate one case. Return (succeeded, parsed JSON or None, stderr)."""
    expression = (
        EXPRESSION.replace("@FLAKE@", json.dumps(f"git+file://{ROOT}"))
        .replace("@CASE@", json.dumps(case))
        .replace("@FIXTURE@", json.dumps(fixture))
        .replace("@PATCH_NAME@", PATCH_NAME)
    )
    result = subprocess.run(
        [
            "nix",
            "--extra-experimental-features",
            "nix-command flakes",
            "eval",
            "--impure",
            "--json",
            "--expr",
            expression,
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode:
        return False, None, result.stderr
    return True, json.loads(result.stdout), result.stderr


def check_unchanged():
    """Return (findings, nixpkgs' Darwin patch as {name, sha256}, or None)."""
    ok, value, stderr = evaluate("unchanged")
    if not ok:
        return [f"unchanged: the pinned patch list does not evaluate:\n{stderr}"], None
    findings = []
    if value["drvPath"] != value["flakeDrvPath"]:
        findings.append(
            f"unchanged: drvPath {value['drvPath']} differs from packages.aarch64-darwin.gnat "
            f"{value['flakeDrvPath']}, so the harness changes more than the patch list"
        )
    patches = value["nixpkgsDarwinPatches"]
    if len(patches) != 1:
        findings.append(f"unchanged: nixpkgs gives GCC 13 {len(patches)} {PATCH_NAME} patches, expected 1: {patches}")
        return findings, None
    return findings, patches[0]


def check_refused(case, fixture=None, mentions=()):
    """Return the findings for a case that must refuse at evaluation.

    The error must contain every string in `mentions`, which name the reason.
    """
    ok, value, stderr = evaluate(case, fixture)
    if ok:
        return [f"{case}: evaluated to {value} instead of refusing"]
    missing = [text for text in ("error:", *mentions) if text not in stderr]
    if missing:
        return [f"{case}: nix eval failed, but its output lacks {missing}:\n{stderr}"]
    return []


def main():
    findings, original = check_unchanged()
    if original is not None:
        findings += check_refused("removed", mentions=["found 0"])
        findings += check_refused("changed", mentions=["found 0"])
        findings += check_refused("duplicated")
        with tempfile.TemporaryDirectory() as scratch:
            fixture = Path(scratch) / original["name"]
            fixture.write_text("not the pinned patch\n")
            findings += check_refused("wrong-content", str(fixture), mentions=[original["sha256"]])
    if findings:
        print("\n".join(findings), file=sys.stderr)
        return 1
    print("Apple Silicon GNAT accepts only the pinned Darwin patch and refuses every other selection")
    return 0


if __name__ == "__main__":
    sys.exit(main())
