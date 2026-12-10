"""Check that the native GNAT host-generator binding names the command it refuses.

On aarch64-darwin, languages/ada/default.nix appends a binding to the GCC
postPatch. It rewrites five exact original host-generator command lines so they
run with the bootstrap compiler's runtime: in gcc/ada/Make-generated.in the
gen_il compile, the gen_il execution and the combined xsnamest
compile/execution; in gcc/ada/gcc-interface/Makefile.in the xoscons compile and
the xoscons execution. Each line must occur exactly once (`grep -Fxc`), and a
missing, duplicated or altered line stops the build. The three Make-generated.in
bindings printed one fixed message and the two xoscons bindings another, so a
refusal after a GCC bump did not say which command had changed, or how.

The check runs the real generated script, not a copy: it evaluates
packages.aarch64-darwin.gnat.cc.drvAttrs.postPatch (the unwrapped compiler's
postPatch, as its builder receives it) with `nix eval`, from any host, and runs
the binding appended after the traced original hook with Bash, under the
builder's `set -euo pipefail`, in a scratch tree. No compiler and no Darwin
host are needed.

Cases:

- Every original line once: the binding exits 0 and rewrites exactly the five
  lines, each to run with DYLD_LIBRARY_PATH set.
- For each of the five commands, its line deleted, duplicated, or altered (a
  trailing space): the binding exits 1, and its refusal names that command,
  and no other, with the number of exact original lines it found (0, 2, 0).

The scratch Make-generated.in and Makefile.in are excerpts of the pinned GCC
13.4 source around the five lines. The scratch config.gcc holds the case that
the Darwin target binding, which runs first, requires; it comes from the
nixpkgs Darwin patch, not from the release tarball. `substituteInPlace` is a
stand-in for the stdenv function's `--replace-fail` form, the only form the
binding uses. Exits 0 when every case passes and 1 otherwise.
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

POSTPATCH = "packages.aarch64-darwin.gnat.cc.drvAttrs.postPatch"
# languages/ada/default.nix wraps the original postPatch in this traced
# function and appends the native binding after the call.
TRACED_HOOK_CALL = "\n}\n_ct_gnat_native_postpatch_trace\n"

MAKE_GENERATED = "gcc/ada/Make-generated.in"
GNAT_MAKEFILE = "gcc/ada/gcc-interface/Makefile.in"
CONFIG_GCC = "gcc/config.gcc"

# (the name its refusal must give, file, exact original line), in binding order.
COMMANDS = [
    ("gen_il compile", MAKE_GENERATED, "\tcd ada/gen_il; gnatmake -q -g $(GEN_IL_FLAGS) gen_il-main"),
    ("gen_il execution", MAKE_GENERATED, "\t- cd ada/gen_il; ./gen_il-main"),
    ("xsnamest compile/execution", MAKE_GENERATED, "\tcd ada/bldtools/snamest; gnatmake -q xsnamest ; ./xsnamest"),
    ("xoscons compile", GNAT_MAKEFILE, "\t(cd ./bldtools/oscons ; gnatmake -q xoscons)"),
    ("xoscons execution", GNAT_MAKEFILE, "\t    ../bldtools/oscons/xoscons s-oscons)"),
]

# How each mutation changes the line, and how many exact lines it leaves.
MUTATIONS = {
    "deleted": (lambda line: "", 0),
    "duplicated": (lambda line: f"{line}\n{line}\n", 2),
    "altered": (lambda line: f"{line} \n", 0),
}

SOURCES = {
    MAKE_GENERATED: (
        "ada/stamp-gen_il: $(fsrcdir)/ada/gen_il*\n"
        "\t$(MKDIR) ada/gen_il\n"
        "\tcd ada/gen_il; gnatmake -q -g $(GEN_IL_FLAGS) gen_il-main\n"
        "\t# Ignore errors to work around finalization issues in older compilers\n"
        "\t- cd ada/gen_il; ./gen_il-main\n"
        "\t$(fsrcdir)/../move-if-change ada/gen_il/seinfo_tables.ads ada/seinfo_tables.ads\n"
        "\ttouch ada/stamp-gen_il\n"
        "\n"
        "ada/stamp-snames : ada/snames.ads-tmpl ada/snames.adb-tmpl ada/snames.h-tmpl"
        " ada/xsnamest.adb ada/xutil.ads ada/xutil.adb\n"
        "\t-$(MKDIR) ada/bldtools/snamest\n"
        "\t$(RM) $(addprefix ada/bldtools/snamest/,$(notdir $^))\n"
        "\t$(CP) $^ ada/bldtools/snamest\n"
        "\tcd ada/bldtools/snamest; gnatmake -q xsnamest ; ./xsnamest\n"
        "\t$(fsrcdir)/../move-if-change ada/bldtools/snamest/snames.ns ada/snames.ads\n"
        "\ttouch ada/stamp-snames\n"
    ),
    GNAT_MAKEFILE: (
        "./bldtools/oscons/xoscons: xoscons.adb xutil.ads xutil.adb\n"
        "\t-$(MKDIR) ./bldtools/oscons\n"
        "\t$(RM) $(addprefix ./bldtools/oscons/,$(notdir $^))\n"
        "\t$(CP) $^ ./bldtools/oscons\n"
        "\t(cd ./bldtools/oscons ; gnatmake -q xoscons)\n"
        "\n"
        "$(RTSDIR)/s-oscons.ads: ../stamp-gnatlib1-$(RTSDIR) s-oscons-tmplt.c gsocket.h"
        " ./bldtools/oscons/xoscons\n"
        "\t$(RM) $(RTSDIR)/s-oscons-tmplt.i $(RTSDIR)/s-oscons-tmplt.s\n"
        "\t(cd $(RTSDIR) ; \\\n"
        "\t    $(OSCONS_CPP) ; \\\n"
        "\t    $(OSCONS_EXTRACT) ; \\\n"
        "\t    ../bldtools/oscons/xoscons s-oscons)\n"
    ),
    CONFIG_GCC: (
        "# Figure out if we need to enable heap trampolines\n"
        "# and variadic functions handling.\n"
        "case ${target} in\n"
        "aarch64*-*-darwin2*)\n"
        "  # This applies to arm64 Darwin variadic funtions.\n"
        '  tm_defines="$tm_defines STACK_USE_CUMULATIVE_ARGS_INIT=1"\n'
        "  # Executable stack is forbidden.\n"
        '  tm_defines="$tm_defines HEAP_TRAMPOLINES_INIT=1"\n'
        "  ;;\n"
        "*)\n"
        '  tm_defines="$tm_defines STACK_USE_CUMULATIVE_ARGS_INIT=0"\n'
        '  tm_defines="$tm_defines HEAP_TRAMPOLINES_INIT=0"\n'
        "  ;;\n"
        "esac\n"
    ),
}

# The stdenv builder runs postPatch with errexit, nounset and pipefail; the
# binding must refuse by name under them, not abort before its message.
PRELUDE = r"""set -euo pipefail
# Stand-in for stdenv's substituteInPlace, `--replace-fail` form only: every
# occurrence is replaced, and a pattern that matches nothing fails.
substituteInPlace() {
  local file=$1 content pattern replacement
  shift
  content=$(cat "$file"; printf x)
  content=${content%x}
  while (($#)); do
    if [ "$1" != --replace-fail ] || (($# < 3)); then
      printf 'substituteInPlace stand-in: unsupported arguments: %s\n' "$*" >&2
      return 1
    fi
    pattern=$2 replacement=$3
    shift 3
    if [[ $content != *"$pattern"* ]]; then
      printf 'substituteInPlace stand-in: pattern %q matches nothing in %s\n' "$pattern" "$file" >&2
      return 1
    fi
    content=${content//"$pattern"/"$replacement"}
  done
  printf '%s' "$content" > "$file"
}
"""


def generated_binding():
    """Return the binding the generated postPatch runs after the original hook."""
    result = subprocess.run(
        ["nix", "eval", "--no-write-lock-file", "--raw", f"{ROOT}#{POSTPATCH}"],
        capture_output=True,
        text=True,
    )
    if result.returncode:
        raise RuntimeError(f"nix eval {POSTPATCH} failed:\n{result.stderr}")
    if result.stdout.count(TRACED_HOOK_CALL) != 1:
        raise RuntimeError(f"{POSTPATCH} does not call the traced original hook exactly once")
    return result.stdout.split(TRACED_HOOK_CALL, 1)[1]


def run_binding(binding, sources):
    """Run the binding in a scratch tree holding `sources`.

    Return (exit status, stderr, the files afterwards).
    """
    with tempfile.TemporaryDirectory() as scratch:
        tree = Path(scratch) / "gcc-source"
        for name, text in sources.items():
            path = tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        script = Path(scratch) / "binding.sh"
        script.write_text(PRELUDE + binding)
        result = subprocess.run(["bash", str(script)], cwd=tree, capture_output=True, text=True)
        after = {name: (tree / name).read_text() for name in sources}
    return result.returncode, result.stderr, after


def check_positive(binding):
    """Every original line once: exit 0, and exactly those lines rewritten."""
    status, stderr, after = run_binding(binding, SOURCES)
    if status != 0:
        return [f"original sources: binding exited {status}, expected 0:\n{stderr}"]
    findings = []
    for name in [MAKE_GENERATED, GNAT_MAKEFILE]:
        before_lines = SOURCES[name].split("\n")
        after_lines = after[name].split("\n")
        expected = sorted(before_lines.index(line) for _, file, line in COMMANDS if file == name)
        changed = [i for i, (old, new) in enumerate(zip(before_lines, after_lines)) if old != new]
        if len(after_lines) != len(before_lines) or changed != expected:
            findings.append(f"original sources: {name} changed lines {changed}, expected exactly {expected}")
        elif not all("DYLD_LIBRARY_PATH=" in after_lines[i] for i in expected):
            findings.append(f"original sources: a rewritten line of {name} does not set DYLD_LIBRARY_PATH")
    return findings


def check_refusal(binding, label, file, line, mutation):
    """One command's line mutated: exit 1, naming that command and its count."""
    change, count = MUTATIONS[mutation]
    sources = dict(SOURCES)
    sources[file] = sources[file].replace(f"{line}\n", change(line), 1)
    status, stderr, _ = run_binding(binding, sources)
    case = f"{label} {mutation}"
    if status != 1:
        return [f"{case}: binding exited {status}, expected 1:\n{stderr}"]
    refusal = stderr.strip().splitlines()[-1] if stderr.strip() else ""
    others = [other for other, _, _ in COMMANDS if other != label and other in refusal]
    if not re.search(rf"{re.escape(label)}\b.*(?<!\d){count}(?!\d)", refusal) or others:
        return [f"{case}: refusal does not name {label!r} with count {count}: {refusal!r}"]
    return []


def main():
    try:
        binding = generated_binding()
    except RuntimeError as error:
        print(f"FAIL: {error}")
        return 1
    for name, text in SOURCES.items():
        for label, file, line in COMMANDS:
            if file == name and text.split("\n").count(line) != 1:
                print(f"FAIL: the scratch {name} does not hold the {label} line exactly once")
                return 1
    findings = check_positive(binding)
    cases = 1
    for label, file, line in COMMANDS:
        for mutation in MUTATIONS:
            findings += check_refusal(binding, label, file, line, mutation)
            cases += 1
    for finding in findings:
        print(f"FAIL: {finding}")
    if findings:
        print(f"{len(findings)} of {cases} cases failed")
        return 1
    print(f"ok: {cases} cases; each refusal names its command and the exact-line count")
    return 0


if __name__ == "__main__":
    sys.exit(main())
