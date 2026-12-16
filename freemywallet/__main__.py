"""Run the app: ``python -m freemywallet [--port 8000] [--no-browser]``."""

from __future__ import annotations

import argparse
import sys
import threading
import webbrowser

# Kept on purpose: an older Python must get this message, not a SyntaxError.
if sys.version_info < (3, 11):  # noqa: UP036
    sys.exit("FreeMyWallet needs Python 3.11 or newer.")

import uvicorn

from .config import DEFAULT_PORT, HOST
from .main import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="freemywallet")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    args = parser.parse_args()

    url = f"http://{HOST}:{args.port}"
    if not args.no_browser:
        # Give the server a moment to start before opening the page.
        threading.Timer(1.5, webbrowser.open, args=(url,)).start()
    print(f"FreeMyWallet running at {url}  (Ctrl+C to stop)")
    uvicorn.run(create_app(), host=HOST, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
