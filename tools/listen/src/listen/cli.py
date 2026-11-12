"""Command line: listen build | serve | demo."""

from __future__ import annotations

import argparse
import contextlib
import functools
import http.server
import socket
import sys
from pathlib import Path


def repo_root() -> Path:
    here = Path.cwd().resolve()
    for p in [here, *here.parents]:
        if (p / "AGENTS.md").exists() and (p / ".git").exists():
            return p
    return here


def lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packet is sent
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def cmd_build(a: argparse.Namespace) -> int:
    from .build import ManifestError, build

    manifest = Path(a.manifest)
    if not manifest.exists():
        print(f"error: {manifest} does not exist", file=sys.stderr)
        return 2
    name = manifest.resolve().name if manifest.is_dir() else manifest.stem
    out = Path(a.out) if a.out else repo_root() / "cache" / "listen" / name
    try:
        build(manifest, out, target_lufs=a.target_lufs, fmt=a.format, embed=not a.no_embed)
    except (ManifestError, OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(f"open: file://{out.resolve()}/index.html")
    print(f"or:   uv run --project tools/listen listen serve {out}")
    return 0


def cmd_serve(a: argparse.Namespace) -> int:
    d = Path(a.dir)
    if not (d / "index.html").exists():
        print(f"error: no index.html in {d}", file=sys.stderr)
        return 2
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(d))
    try:
        srv = http.server.ThreadingHTTPServer(("0.0.0.0", a.port), handler)
    except OSError as e:
        print(
            f"error: cannot bind port {a.port}: {e} (try --port 0 for any free port)",
            file=sys.stderr,
        )
        return 2
    port = srv.server_address[1]
    print(f"serving {d.resolve()}", flush=True)
    print(f"  this machine: http://localhost:{port}/", flush=True)
    print(f"  LAN (phone):  http://{lan_ip()}:{port}/", flush=True)
    with contextlib.suppress(KeyboardInterrupt):
        srv.serve_forever()
    return 0


def cmd_demo(a: argparse.Namespace) -> int:
    from .demo import make_demo

    out = Path(a.out) if a.out else repo_root() / "cache" / "listen" / "demo"
    make_demo(out)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="listen", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="folder of clips (or manifest.json) -> A/B listening page")
    b.add_argument("manifest", metavar="folder|manifest.json")
    b.add_argument("--target-lufs", type=float, help="default: -20 (or the manifest's value)")
    b.add_argument("--out", help="default: <repo>/cache/listen/<manifest name>")
    b.add_argument("--format", choices=["flac", "wav"], default="flac")
    b.add_argument(
        "--no-embed",
        action="store_true",
        help="skip the base64 copies that make file:// work (page then needs `listen serve`)",
    )
    b.set_defaults(fn=cmd_build)
    s = sub.add_parser("serve", help="serve a built page on 0.0.0.0 and print the LAN URL")
    s.add_argument("dir")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(fn=cmd_serve)
    d = sub.add_parser("demo", help="generate synthetic clips and build cache/listen/demo")
    d.add_argument("--out")
    d.set_defaults(fn=cmd_demo)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
