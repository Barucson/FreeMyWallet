#!/usr/bin/env sh
# FreeMyWallet launcher for Linux and macOS.
# Creates .venv on first run, installs requirements, starts the server
# on http://127.0.0.1:8000 and opens the browser.
set -e
cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
    PYTHON="$(command -v python3 || command -v python || true)"
    if [ -z "$PYTHON" ]; then
        echo "Python 3.11 or newer is required: https://www.python.org/downloads/" >&2
        exit 1
    fi
    echo "Creating virtual environment in .venv ..."
    "$PYTHON" -m venv .venv
fi

if ! .venv/bin/python -c "import sys; sys.exit(sys.version_info < (3, 11))"; then
    echo "FreeMyWallet needs Python 3.11 or newer. Delete the .venv folder after upgrading Python." >&2
    exit 1
fi

echo "Checking dependencies ..."
.venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt

exec .venv/bin/python -m freemywallet "$@"
