from __future__ import annotations

import argparse
import json
from pathlib import Path

from .application import Application
from .server import serve


def main() -> None:
    parser = argparse.ArgumentParser(description="AI productivity effectiveness research lab")
    parser.add_argument("command", nargs="?", default="serve", choices=["serve", "report", "summary"])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8151)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    if args.command == "serve":
        serve(root, args.host, args.port)
        return
    app = Application(root)
    if args.command == "summary":
        print(json.dumps(app.dashboard(), ensure_ascii=False, indent=2))
    else:
        print(app.export_report())


if __name__ == "__main__":
    main()
