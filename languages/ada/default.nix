# Native Ada compiler and GPRBuild; preserve existing producers elsewhere.
{ pkgs }:
let
  system = pkgs.stdenv.hostPlatform.system;
  nativeAppleSilicon = system == "aarch64-darwin";
  # Systems with a nixpkgs GNAT producer. nixpkgs' GNAT 13 bootstrap has no
  # aarch64-linux entry, and forcing `pkgs.gnat` there throws "Unsupported
  # system" instead of falling back, so every other system exports no GNAT.
  nixpkgsGnatSystems = [
    "x86_64-linux"
    "x86_64-darwin"
  ];
  bootstrapCompiler = pkgs.callPackage ./native-bootstrap.nix { majorVersion = "13"; };
  bootstrap = pkgs.wrapCCWith {
    cc = bootstrapCompiler;
    bintools = pkgs.bintoolsDualAs;
    # Darwin GCC already searches these native installation prefixes; adding
    # them through -B makes its %P specs emit duplicate LC_RPATH commands.
    extraBuildCommands = pkgs.lib.optionalString nativeAppleSilicon ''
      supportFile="$out/nix-support/cc-cflags"
      test -f "$supportFile" && test ! -L "$supportFile"
      basePath="${bootstrapCompiler}/lib/gcc/aarch64-apple-darwin23.2.0/${bootstrapCompiler.gccVersion}"
      expected=" -B${bootstrapCompiler}/lib -B$basePath -I$basePath/adainclude "
      if ! printf '%s' "$expected" | cmp -s - "$supportFile"; then
        printf '%s\n' 'GNAT bootstrap cc-cflags changed; refusing prefix removal' >&2
        exit 1
      fi
      flags="$expected"
      genericPrefix="-B${bootstrapCompiler}/lib"
      flags="''${flags/ $genericPrefix/}"
      flags="''${flags/ -B$basePath/}"
      printf '%s' "$flags" > "$supportFile"

      # The upstream driver's self-spec defaults --sysroot to whichever of the
      # host Xcode or CommandLineTools SDK exists, so links read the host's
      # libSystem stubs (unresolvable by this ld64 under Xcode 26) instead of
      # the stdenv SDK. Pin the sysroot to the wrapper's SDKROOT.
      hookFile="$out/nix-support/cc-wrapper-hook"
      test ! -e "$hookFile"
      cat > "$hookFile" <<'EOF'
      _ctSysrootGiven=0
      for _ctParam in ''${params+"''${params[@]}"}; do
        case "$_ctParam" in
          -isysroot* | --sysroot | --sysroot=*) _ctSysrootGiven=1 ;;
        esac
      done
      if [[ "$_ctSysrootGiven" = 0 && -n "''${SDKROOT:-}" && "$*" != -v ]]; then
        extraBefore=(-isysroot "$SDKROOT" ''${extraBefore+"''${extraBefore[@]}"})
      fi
      unset _ctSysrootGiven _ctParam
      EOF
    '';
  };
  # These are the exact pinned nixpkgs gnat13 producer arguments. The
  # existing Darwin x86 stdenv override does not apply on Apple Silicon.
  compiler = pkgs.wrapCC (
    (pkgs.gcc13.cc.override {
      name = "gnat";
      langC = true;
      langCC = false;
      langAda = true;
      profiledCompiler = false;
      gnat-bootstrap = bootstrap;
      stdenv = pkgs.stdenv;
    }).overrideAttrs
      (
        old:
        let
          targetName = "gcc-13-darwin-aarch64-support.patch";
          matching = builtins.filter (
            patch:
            builtins.baseNameOf (toString patch)
            == "primbvxya494zf2b4zpbh7qaygijw1vk-gcc-13-darwin-aarch64-support.patch"
          ) old.patches;
          originalPatch =
            assert builtins.length matching == 1;
            builtins.head matching;
          originalText =
            assert
              builtins.hashFile "sha256" originalPatch
              == "c6a9010c5619e9f768c2da91de457b6d1f1ae02bb5d510e8912cc69f59376b5c";
            builtins.readFile originalPatch;
          # Bootstrap-built Ada host generators need their matching libgcc ABI.
          hostGeneratorRuntime =
            "DYLD_LIBRARY_PATH=\"${bootstrapCompiler}/lib$" + "\${DYLD_LIBRARY_PATH:+:$$DYLD_LIBRARY_PATH}\"";
          # Each exact original command line must occur once. A refusal names
          # the command and the number of exact lines found, so a GCC bump says
          # which command changed. grep -c exits 1 on a zero count; `|| true`
          # keeps errexit from stopping the build before the refusal prints.
          bindHostGenerator = name: original: replacement: ''
            originalCommandCount=$(grep -Fxc ${pkgs.lib.escapeShellArg original} gcc/ada/Make-generated.in) || true
            if [ "$originalCommandCount" -ne 1 ]; then
              printf 'GNAT host generator command changed; refusing runtime binding of %s: found %s exact original lines in %s, expected 1\n' \
                ${pkgs.lib.escapeShellArg name} "$originalCommandCount" gcc/ada/Make-generated.in >&2
              exit 1
            fi
            substituteInPlace gcc/ada/Make-generated.in \
              --replace-fail ${pkgs.lib.escapeShellArg original} ${pkgs.lib.escapeShellArg replacement}
          '';
          # The Darwin patch enables heap trampolines (the stack is never
          # executable on Apple Silicon) and the Apple stack-argument layout
          # only for versioned aarch64-*-darwin2* targets. Nixpkgs configures
          # the unversioned arm64-apple-darwin triple, which silently fell back
          # to stack trampolines; GNAT-built tools then fault on the first
          # nested-subprogram callback (gprbuild hangs in XMLAda's project scan).
          darwinDefaultsCase = "# and variadic functions handling.\ncase \${target} in\naarch64*-*-darwin2*)";
          bindDarwinDefaults = ''
            if [ "$(grep -Fxc 'aarch64*-*-darwin2*)' gcc/config.gcc)" -ne 1 ] ||
                ! grep -Fq 'tm_defines="$tm_defines HEAP_TRAMPOLINES_INIT=1"' gcc/config.gcc; then
              printf '%s\n' 'GCC Darwin target defaults changed; refusing triple binding' >&2
              exit 1
            fi
            substituteInPlace gcc/config.gcc \
              --replace-fail ${pkgs.lib.escapeShellArg darwinDefaultsCase} ${
                pkgs.lib.escapeShellArg (
                  builtins.replaceStrings [ "darwin2*)" ] [ "darwin2* | aarch64*-*-darwin)" ] darwinDefaultsCase
                )
              }
          '';
          # As bindHostGenerator, for the two xoscons commands.
          bindOsconsHostGenerator = name: original: replacement: ''
            originalCommandCount=$(grep -Fxc ${pkgs.lib.escapeShellArg original} gcc/ada/gcc-interface/Makefile.in) || true
            if [ "$originalCommandCount" -ne 1 ]; then
              printf 'GNAT xoscons host command changed; refusing runtime binding of %s: found %s exact original lines in %s, expected 1\n' \
                ${pkgs.lib.escapeShellArg name} "$originalCommandCount" gcc/ada/gcc-interface/Makefile.in >&2
              exit 1
            fi
            substituteInPlace gcc/ada/gcc-interface/Makefile.in \
              --replace-fail ${pkgs.lib.escapeShellArg original} ${pkgs.lib.escapeShellArg replacement}
          '';
          # Only unchanged context follows the preceding install-name patch.
          composedPatch = pkgs.writeText targetName (
            builtins.replaceStrings
              [ "-Wl,-install_name,@rpath/libgnat" "-Wl,-install_name,@rpath/libgnarl" ]
              [ "-Wl,-install_name,$(ADA_RTL_DSO_DIR)/libgnat" "-Wl,-install_name,$(ADA_RTL_DSO_DIR)/libgnarl" ]
              originalText
          );
        in
        {
          # Dependency setup hooks reset CC before preConfigure.
          preConfigure = (old.preConfigure or "") + ''
            export CC=${bootstrap}/bin/gcc
            export CXX=${bootstrap}/bin/g++
            # The selected wrapper already injects this exact libc CRT prefix.
            # Repeating it in nested build flags makes Darwin GCC emit duplicate
            # LC_RPATH entries; retain the wrapper prefix and every other flag.
            libcPrefix="-B${pkgs.stdenv.cc.libc}/lib/"
            fixedBuildFlags=0
            seenBuildFlagKeys=" "
            for flagIndex in "''${!makeFlagsArray[@]}"; do
              case "''${makeFlagsArray[$flagIndex]}" in
                CFLAGS_FOR_BUILD=*|CXXFLAGS_FOR_BUILD=*|FLAGS_FOR_BUILD=*)
                  originalFlags="''${makeFlagsArray[$flagIndex]}"
                  flagKey="''${originalFlags%%=*}"
                  if [[ "$seenBuildFlagKeys" == *" $flagKey "* ]] ||
                      [[ "$originalFlags" == *$'\n'* || "$originalFlags" == *$'\r'* ]] ||
                      [ "$originalFlags" != "$flagKey=$EXTRA_FLAGS_FOR_BUILD $EXTRA_LDFLAGS_FOR_BUILD" ]; then
                    printf '%s\n' 'GNAT native build flag shape changed; refusing duplicate removal' >&2
                    exit 1
                  fi
                  seenBuildFlagKeys="$seenBuildFlagKeys$flagKey "
                  changedFlags="''${originalFlags/ $libcPrefix / }"
                  if [ "$changedFlags" = "$originalFlags" ] ||
                      [[ " $changedFlags " == *" $libcPrefix "* ]]; then
                    printf '%s\n' 'GNAT native build libc prefix changed; refusing duplicate removal' >&2
                    exit 1
                  fi
                  makeFlagsArray[$flagIndex]="$changedFlags"
                  fixedBuildFlags=$((fixedBuildFlags + 1))
                  ;;
              esac
            done
            test "$fixedBuildFlags" -eq 3
          '';
          # Preserve failed configure status while exposing its real probe log.
          failureHook = (old.failureHook or "") + ''
            if [ -f config.log ] && [ ! -L config.log ]; then
              printf '%s\n' 'GNAT native configure diagnostic: first 240 config.log lines'
              sed -n '1,240p' config.log
              printf '%s\n' 'GNAT native bootstrap wrapper: exact generated flags'
              for supportFile in cc-cflags cc-ldflags gnat-cflags gnat-ldflags; do
                supportPath=${bootstrap}/nix-support/$supportFile
                if [ -f "$supportPath" ] && [ ! -L "$supportPath" ]; then
                  printf '%s\n' "$supportPath"
                  sed -n '1,40p' "$supportPath"
                fi
              done
              printf '%s\n' 'GNAT native bootstrap: original C conftest link dry run'
              ${bootstrap}/bin/gcc -### -o conftest conftest.c 2>&1
            fi
            for component in fixincludes libcpp libiberty; do
              subconfigureLog="build-arm64-apple-darwin/$component/config.log"
              if [ -f "$subconfigureLog" ] && [ ! -L "$subconfigureLog" ]; then
                printf '%s\n' "GNAT native subconfigure diagnostic: $subconfigureLog first 240 lines"
                sed -n '1,240p' "$subconfigureLog"
              fi
            done
          '';
          # Parse gettext declarations before defining the setlocale fallback.
          patches =
            (map (
              patch:
              if
                builtins.baseNameOf (toString patch)
                == "primbvxya494zf2b4zpbh7qaygijw1vk-gcc-13-darwin-aarch64-support.patch"
              then
                composedPatch
              else
                patch
            ) old.patches)
            ++ [ ../c-cpp/gcc13-gettext-order.patch ];
          # Scope tracing to the original hook and restore inherited shell options.
          postPatch =
            "_ct_gnat_native_postpatch_trace() {\nlocal -\nset -x\n"
            + (old.postPatch or "")
            + "\n}\n_ct_gnat_native_postpatch_trace\n"
            + pkgs.lib.optionalString nativeAppleSilicon (
              bindDarwinDefaults
              +
                bindHostGenerator "gen_il compile" "\tcd ada/gen_il; gnatmake -q -g $(GEN_IL_FLAGS) gen_il-main"
                  "\tcd ada/gen_il; ${hostGeneratorRuntime} ${bootstrap}/bin/gnatmake -q -g $(GEN_IL_FLAGS) gen_il-main"
              +
                bindHostGenerator "gen_il execution" "\t- cd ada/gen_il; ./gen_il-main"
                  "\t- cd ada/gen_il; ${hostGeneratorRuntime} ./gen_il-main"
              +
                bindHostGenerator "xsnamest compile/execution"
                  "\tcd ada/bldtools/snamest; gnatmake -q xsnamest ; ./xsnamest"
                  "\tcd ada/bldtools/snamest; ${hostGeneratorRuntime} ${bootstrap}/bin/gnatmake -q xsnamest ; ${hostGeneratorRuntime} ./xsnamest"
              +
                bindOsconsHostGenerator "xoscons compile" "\t(cd ./bldtools/oscons ; gnatmake -q xoscons)"
                  "\t(cd ./bldtools/oscons ; ${hostGeneratorRuntime} ${bootstrap}/bin/gnatmake -q xoscons)"
              +
                bindOsconsHostGenerator "xoscons execution" "\t    ../bldtools/oscons/xoscons s-oscons)"
                  "\t    ${hostGeneratorRuntime} ../bldtools/oscons/xoscons s-oscons)"
            );
        }
      )
  );
  packages = pkgs.callPackage (pkgs.path + "/pkgs/top-level/ada-packages.nix") {
    gnat = compiler;
  };
in
if nativeAppleSilicon then
  {
    gnat = compiler;
    default = compiler;
    gprbuild = packages.gprbuild.override {
      xmlada = packages.xmlada.overrideAttrs (previous: {
        # Use the Nix builder allocation for both XMLAda scheduling surfaces,
        # as the owning GPRBuild package already does. Zero autodetection would
        # otherwise escape that allocation in the command and project switches.
        makeFlags = (previous.makeFlags or [ ]) ++ [
          "GPRBUILD_OPTIONS=-v"
          "PROCESSORS=$(NIX_BUILD_CORES)"
        ];
      });
    };
  }
else if builtins.elem system nixpkgsGnatSystems then
  {
    gnat = pkgs.gnat or pkgs.gnatPackages.gnat or null;
    default = pkgs.gnat or pkgs.gnatPackages.gnat or null;
    gprbuild = pkgs.gprbuild or pkgs.gnatPackages.gprbuild or null;
  }
else
  # No GNAT producer on this system: export nothing, so the attributes are
  # absent rather than throwing when a consumer evaluates them.
  { }
