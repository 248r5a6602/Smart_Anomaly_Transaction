"""Start the historical analyst workspace on this computer."""

import argparse
import errno
import hashlib
import json
import sys
import webbrowser
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def verify_release():
    manifest = ROOT / "release-manifest.json"
    if not manifest.exists():  # Working checkout, before packaging.
        return
    for name, expected in json.loads(manifest.read_text(encoding="utf-8"))["sha256"].items():
        path = ROOT / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Release file missing or changed: {name}. Extract a fresh copy.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check release files and model startup, then exit.")
    args = parser.parse_args()
    verify_release()
    from src.local_api import create_server

    try:
        server = create_server(port=0 if args.check else 8000)
    except OSError as error:
        if error.errno != errno.EADDRINUSE and getattr(error, "winerror", None) != 10048:
            raise
        server = create_server(port=0)
    with server:
        if args.check:
            print("Dashboard startup check passed.")
            return
        url = f"http://127.0.0.1:{server.server_port}/dashboard"
        print(f"Dashboard ready. Open {url}\nKeep this window open. Press Ctrl+C to stop.", flush=True)
        try:
            webbrowser.open(url)
        except webbrowser.Error:
            print("Open the address above in your browser.")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    try:
        main()
    except (ImportError, OSError, ValueError) as error:
        print(f"Could not start the dashboard: {error}\nSee START_HERE.md for setup.", file=sys.stderr)
        sys.exit(1)
