{ pkgs ? import <nixpkgs> { } }:

let
  python = pkgs.python3.withPackages (ps: with ps; [
    pyyaml
    jsonschema
    pytest
    hatchling
    build
  ]);

  cli = pkgs.writeShellScriptBin "fm-action-kit" ''
    exec ${python}/bin/python -m fm_action_kit "$@"
  '';
in
pkgs.mkShell {
  name = "fm-action-kit-dev";

  packages = [
    python
    cli
    pkgs.ruff
    pkgs.git
    pkgs.glib.bin # gdbus for Follow Symbolic Links
    pkgs.imagemagick # magick for Join Images
  ];

  # Import the live checkout rather than a copy in the Nix store.
  PYTHONPATH = toString ./src;

  # Test-only library path: no global LD_LIBRARY_PATH or runtime dependency.
  FM_ACTION_KIT_TEST_GLIB = "${pkgs.lib.getLib pkgs.glib}/lib/libglib-2.0.so.0";
  FM_ACTION_KIT_TEST_XFCEUTIL = "${pkgs.lib.getLib (pkgs.libxfce4util or pkgs.xfce.libxfce4util)}/lib/libxfce4util.so.7";
}
