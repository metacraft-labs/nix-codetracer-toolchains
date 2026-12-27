# Nim compiler multi-version support
#
# Provides multiple Nim compiler versions for testing and development.
# This module is the canonical source for Nim version management in CodeTracer.
#
# Usage:
#   nimVersions = import ./languages/nim { inherit pkgs; };
#   # Then use nimVersions.nim-1_6, nimVersions.nim-2_0, etc.
#
# Or add to shell packages:
#   packages = [ nimVersions.nim-1_6 nimVersions.nim-2_2 ];

{ pkgs }:
let
  # Nim versions and their corresponding hashes
  # To add a new version (the release tarball is published both as a GitHub
  # release asset and on nim-lang.org; fetchurl tries them in that order):
  #   nix-prefetch-url https://github.com/nim-lang/website/releases/download/downloads/nim-X.Y.Z.tar.xz
  #   nix hash convert --hash-algo sha256 --to sri <hash>
  versions = {
    "1.6.20" = "sha256-/+0EdQTR/K9hDw3Xzz4Ce+kaKSsMnFEWFQTC87mE/7k=";
    "2.0.14" = "sha256-1CC5VYMylLeGHj+2UCHawm0cGcUoxNbhOczTeeLBWkM=";
    "2.2.6" = "sha256-ZXsOPV3veIFI0qh/phI/p1Wy2SytMe9g/SYeRReFUos=";
    "2.2.8" = "sha256-EUGRr6CDxQWdy+XOiNvk9CVCz/BOLDAXZo7kOLwLjPw=";
  };

  # Build Nim for a specific version
  mkNim =
    version: hash:
    pkgs.nim-unwrapped.overrideAttrs (old: {
      inherit version;
      pname = "nim";
      src = pkgs.fetchurl {
        urls = [
          "https://github.com/nim-lang/website/releases/download/downloads/nim-${version}.tar.xz"
          "https://nim-lang.org/download/nim-${version}.tar.xz"
        ];
        inherit hash;
      };
      # Clear nixpkgs patches - they're version-specific and don't apply to other versions.
      # Add back per-version patches as needed.
      patches =
        pkgs.lib.optionals (builtins.compareVersions version "2.2.8" >= 0) [
          # Fix cstring-to-string implicit conversion removed in 2.2.8
          ./excpt-cstring.patch
        ]
        ++ pkgs.lib.optionals (builtins.compareVersions version "2.0" >= 0) [
          # Under --exceptions:goto, run exit procs outside error mode after an
          # unhandled exception, so they neither crash (exit 139) nor get
          # skipped. Not upstream yet; 1.6 has a different nimTestErrorFlag.
          ./goto-exceptions-exit-procs.patch
        ];
    });
in
{
  # Specific versions
  nim-1_6 = mkNim "1.6.20" versions."1.6.20";
  nim-1_6_20 = mkNim "1.6.20" versions."1.6.20";
  nim-2_0 = mkNim "2.0.14" versions."2.0.14";
  nim-2_0_14 = mkNim "2.0.14" versions."2.0.14";
  nim-2_2 = mkNim "2.2.8" versions."2.2.8";
  nim-2_2_6 = mkNim "2.2.6" versions."2.2.6";
  nim-2_2_8 = mkNim "2.2.8" versions."2.2.8";

  # Convenient aliases
  nim1 = mkNim "1.6.20" versions."1.6.20";
  nim2 = mkNim "2.2.8" versions."2.2.8";
  latest = mkNim "2.2.8" versions."2.2.8";
  default = mkNim "2.2.8" versions."2.2.8";

  # Nimble package manager (from nixpkgs). A git hook or `git bisect run` leaks
  # GIT_DIR into the nimble it starts, and nimble's git calls would then answer
  # for that repository; the patch makes nimble clear those variables at startup.
  #
  # On macOS nimble loads OpenSSL with dlopen by leaf name the first time it
  # resolves a dependency over HTTPS (`nimble build` asks api.github.com for
  # Nim's tags), and nothing in a nix macOS environment puts a libssl on dyld's
  # search path: the dlopen returns nil and nimble dies with SIGSEGV ("Attempt
  # to read from nil?"), exit 139. On Linux the same build links OpenSSL at
  # build time. So on Darwin the wrapper puts this OpenSSL first on dyld's
  # fallback path, ahead of dyld's own defaults.
  nimble = pkgs.nimble.overrideAttrs (old: {
    patches = (old.patches or [ ]) ++ [ ./nimble-scrub-git-env.patch ];
    postInstall =
      (old.postInstall or "")
      + pkgs.lib.optionalString pkgs.stdenv.hostPlatform.isDarwin ''
        wrapProgram $out/bin/nimble \
          --prefix DYLD_FALLBACK_LIBRARY_PATH : "${pkgs.lib.getLib pkgs.openssl}/lib" \
          --suffix DYLD_FALLBACK_LIBRARY_PATH : /usr/local/lib \
          --suffix DYLD_FALLBACK_LIBRARY_PATH : /usr/lib
      '';
  });

  # For programmatic access
  inherit versions mkNim;
}
