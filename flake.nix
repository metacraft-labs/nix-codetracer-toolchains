{
  description = "CodeTracer Toolchains - Multi-language toolchain management for CodeTracer projects";

  inputs = {
    nixos-modules = {
      url = "github:metacraft-labs/devops-modules";
      # devops-modules reads Reprobuild from its own metacraft-github-actions
      # input (`nixos-modules.reprobuild`); following ours keeps one
      # Reprobuild pin in this flake. Keep every override here one input
      # deep: Nix 2.28.5, which consumers' dev shells evaluate this flake
      # with, cannot read `a.inputs.b.inputs.c.follows`
      # (tests/check_flake_evaluates_with_oldest_nix.py).
      inputs.metacraft-github-actions.follows = "metacraft-github-actions";
    };

    # The org's single Reprobuild pin (pins/reprobuild.json); runquota is read
    # from it below.
    metacraft-github-actions.url = "github:metacraft-labs/metacraft-github-actions/dev";

    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
    flake-parts.follows = "nixos-modules/flake-parts";

    # Rust toolchain management
    # https://github.com/nix-community/fenix
    fenix = {
      url = "github:nix-community/fenix";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    # Alternative Rust overlay (provides rust-bin interface)
    # https://github.com/oxalica/rust-overlay
    rust-overlay = {
      url = "github:oxalica/rust-overlay";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    # Zig toolchain management
    # https://github.com/mitchellh/zig-overlay
    zig-overlay = {
      url = "github:mitchellh/zig-overlay";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    # Nim development tools (langserver, packages)
    nix-nim-development = {
      url = "github:metacraft-labs/nix-nim-development";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    inputs@{
      self,
      nixpkgs,
      nixos-modules,
      flake-parts,
      fenix,
      rust-overlay,
      zig-overlay,
      nix-nim-development,
      ...
    }:
    flake-parts.lib.mkFlake { inherit inputs; } {
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "x86_64-darwin"
        "aarch64-darwin"
      ];
      imports = [
        nixos-modules.modules.flake.git-hooks
      ];

      flake = {
        mcl.shard-matrix.systemsToBuild = [
          "x86_64-linux"
          "aarch64-darwin"
        ];
        # Export overlays for consumers
        overlays = {
          default = self.overlays.all;

          all = nixpkgs.lib.composeManyExtensions [
            rust-overlay.overlays.default
            zig-overlay.overlays.default
            self.overlays.toolchains
          ];

          toolchains = final: prev: {
            codetracer-toolchains = {
              # Nim versions
              nim = import ./languages/nim { pkgs = final; };

              # Rust versions (via fenix)
              rust = import ./languages/rust {
                pkgs = final;
                fenix = fenix.packages.${final.system};
              };

              # Zig versions (via zig-overlay)
              zig = import ./languages/zig {
                pkgs = final;
                zig-overlay = zig-overlay.packages.${final.system};
              };

              # Go versions
              go = import ./languages/go { pkgs = final; };

              # Python versions
              python = import ./languages/python { pkgs = final; };

              # C/C++ toolchains
              c-cpp = import ./languages/c-cpp { pkgs = final; };

              # D language
              d = import ./languages/d { pkgs = final; };

              # Pascal
              pascal = import ./languages/pascal { pkgs = final; };

              # Crystal
              crystal = import ./languages/crystal { pkgs = final; };

              # Ruby
              ruby = import ./languages/ruby { pkgs = final; };

              # Swift
              swift = import ./languages/swift { pkgs = final; };

              # Fortran
              fortran = import ./languages/fortran { pkgs = final; };

              # Ada
              ada = import ./languages/ada { pkgs = final; };

              # COBOL
              cobol = import ./languages/cobol { pkgs = final; };

              # Julia
              julia = import ./languages/julia { pkgs = final; };

              # Assembly toolchains
              asm = import ./languages/asm { pkgs = final; };

              # Odin
              odin = import ./languages/odin { pkgs = final; };

              # Mojo (wrapper — requires external installation via magic CLI)
              mojo = import ./languages/mojo { pkgs = final; };
            };
          };
        };

        # Export the Nim development flake for langserver etc.
        nimDev = nix-nim-development;
      };

      perSystem =
        {
          pkgs,
          system,
          config,
          ...
        }:
        let
          toolchains = import ./lib/toolchains.nix {
            inherit pkgs;
            fenix = fenix.packages.${system};
            zig-overlay = zig-overlay.packages.${system};
          };

          # RunQuota (`runquota` and `runquotad`), needed by tests/test_runquota_bridge.sh.
          # It is the runquota the pinned repro locks: the runquota-src input of the
          # Reprobuild named by the org's single Reprobuild pin, pins/reprobuild.json in
          # metacraft-github-actions (devops-modules reads the same pin for its
          # packages.<system>.runquota). It is read here directly, so this repository's
          # runquota does not depend on how far behind its locked devops-modules is.
          # getFlake is pure here: the pin's flakeRef carries both rev and narHash.
          runquota =
            (builtins.getFlake inputs.metacraft-github-actions.pins.reprobuild.flakeRef)
            .inputs.runquota-src.packages.${system}.default;
        in
        {
          # Export all toolchain packages
          packages = toolchains.allPackages // {
            default = pkgs.writeShellScriptBin "codetracer-toolchains-info" ''
              echo "CodeTracer Toolchains"
              echo "====================="
              echo ""
              echo "Available language toolchains:"
              echo "  - nim: Nim compiler versions (1.6, 2.0, 2.2)"
              echo "  - rust: Rust toolchains via fenix (stable, nightly, specific versions)"
              echo "  - zig: Zig compiler via zig-overlay (latest, master, specific versions)"
              echo "  - go: Go compiler versions"
              echo "  - python: Python interpreter versions"
              echo "  - c-cpp: C/C++ toolchains (gcc, clang)"
              echo "  - d: D language compiler (dmd, ldc)"
              echo "  - pascal: Free Pascal compiler"
              echo "  - crystal: Crystal compiler"
              echo "  - ruby: Ruby interpreter versions"
              echo "  - swift: Swift compiler"
              echo "  - fortran: GFortran compiler"
              echo "  - ada: GNAT Ada compiler (absent on aarch64-linux)"
              echo "  - cobol: GnuCOBOL compiler"
              echo "  - julia: Julia interpreter versions"
              echo "  - asm: Assembly toolchains (nasm, cross-compilers)"
              echo "  - odin: Odin compiler"
              echo "  - mojo: Mojo compiler (requires external installation)"
              echo ""
              echo "Usage:"
              echo "  Add this flake as an input to your project's flake.nix"
              echo "  Use the overlay or import specific language modules"
            '';
          };

          # CI evaluates checks; retain every actual exported package derivation.
          checks = config.packages;

          # Development shell with all toolchains available
          devShells.default = pkgs.mkShell {
            packages = pkgs.lib.filter (p: p != null) (
              with toolchains;
              [
                # Core toolchains
                nim.default
                rust.stable
                zig.default
                go.default
                python.default

                # C/C++
                c-cpp.gcc
                c-cpp.clang

                # Other languages
                d.ldc
                pascal.fpc
                crystal.default
                ruby.default
                fortran.gfortran
                # Null where languages/ada has no GNAT producer; filtered out below.
                (ada.gnat or null)
                cobol.gnucobol

                # Assembly
                asm.nasm

                # Odin
                odin.default

                # Mojo (wrapper — requires external installation)
                mojo.default

                # Utilities
                pkgs.just
                pkgs.figlet

                # For tests/test_runquota_bridge.sh, so the test runs here as in CI.
                runquota
                pkgs.procps
              ]
            );

            shellHook = ''
              figlet "CT Toolchains"
              echo "All CodeTracer language toolchains are available"
            '';
          };

          # The shell CI runs tests/test_runquota_bridge.sh in. Only what the test calls: it
          # stubs `nix` and never builds a toolchain, so the default shell's compilers would
          # only cost CI a download. mkShellNoCC's stdenv supplies bash, coreutils, gawk, grep
          # and sed; procps supplies `ps`, which the test uses to find and stop its processes.
          devShells.runquota-bridge-test = pkgs.mkShellNoCC {
            packages = [
              runquota
              pkgs.python3
              pkgs.procps
            ];
          };

          # Minimal shell for specific language testing
          devShells.minimal = pkgs.mkShell {
            packages = [
              toolchains.nim.default
              toolchains.rust.stable
              pkgs.just
            ];
          };
        };
    };
}
