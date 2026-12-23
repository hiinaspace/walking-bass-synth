#!/bin/sh
# Cluster job: build one earlier round and render the gate schedules.
# cc-job run --flake . [--extra <round 4 tree>:r4] -- sh tools/gates/render_old.sh r4|r5|r5soft
set -eu
export CARGO_TARGET_DIR=/w/target
mkdir -p out
l=$1; src=/w
[ "$l" = r4 ] && src=/w/r4
[ "$l" = r5soft ] && sed -i 's/^pub const BOARD_K: f64 = 1e7;/pub const BOARD_K: f64 = 3e6;/' crates/dsp/src/fd.rs
(cd $src && cargo build --release --locked -q -p walking-bass-render)
for s in ring sweep; do
  /w/target/release/render tools/gates/midi/$s.mid out/$l-$s.wav --set core=1 &
  [ "$l" = r5 ] && /w/target/release/render tools/gates/midi/$s.mid out/wg-$s.wav --set core=0 &
done; wait
ls -la out
