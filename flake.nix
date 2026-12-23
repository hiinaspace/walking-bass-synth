{
  description = "walking-bass-synth: build shell, also the image for cluster jobs";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { nixpkgs, ... }:
    let
      systems = [ "x86_64-linux" ];
      forAll = f: nixpkgs.lib.genAttrs systems (s: f nixpkgs.legacyPackages.${s});
    in
    {
      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          packages = [
            pkgs.cargo
            pkgs.rustc
            pkgs.clippy
            pkgs.rustfmt
            pkgs.gcc
            (pkgs.python313.withPackages (p: [
              p.numpy
              p.scipy
              p.soundfile
              p.numba
            ]))
          ];
          passthru.ccJobCargoLock = ./Cargo.lock;
        };
      });
    };
}
