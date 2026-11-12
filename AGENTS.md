A plucked double-bass physical-model synth (CLAP, Linux, Bitwig) by Hiina. Read `docs/architecture.md` before changing anything in `crates/`.

- Project state, plan and research live in the owner's private tracker, not in this repo.
- Commits: author Hiina <hiina@hiina.space> (set in this repo's git config), with an `Assisted-by: <Agent>:<model-id>` trailer. Never `Signed-off-by`.
- Rust: stable toolchain, `cargo fmt`, `cargo clippy -- -D warnings`, `cargo test` before reporting done.
- Python (everything under `tools/`): uv only (`uv run`, `uv add`); ruff for format and lint.
- Bulk regenerable output (downloaded reference samples, rendered WAVs, listening pages) goes under `cache/`, which holds a `CACHEDIR.TAG`. The code that creates `cache/` writes the tag. Nothing under `cache/` is committed.
- Do not copy code from GPL projects (OneTrick CHONK, Surge, RipplerX) or from unlicensed repos. This project is MIT OR Apache-2.0.
- Reference audio rendered from commercial instruments (SWAM) stays in `cache/` and is never committed.
- The owner judges sound and feel by ear. Check what can be measured first, then show him the audio.
