#!/bin/sh
# Called from the project directory by the VS Code tasks on macOS.
set -eu

if [ ! -x .venv/bin/python ]; then
    # VS Code Remote SSH may start before Homebrew's shell environment is loaded.
    PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
    for interpreter in python3.13 python3.12 python3; do
        if command -v "$interpreter" >/dev/null 2>&1 &&
            "$interpreter" -c 'import ensurepip, sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
            "$interpreter" -m venv .venv
            break
        fi
    done
    if [ ! -x .venv/bin/python ]; then
        printf '%s\n' 'Install Python 3.12 or newer with venv support before setting up AutoSync.' >&2
        exit 1
    fi
fi

if ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then
    printf '%s\n' 'The existing .venv requires Python 3.12 or newer. Recreate it with a supported interpreter.' >&2
    exit 1
fi

if [ "${1:-}" != "--venv-only" ]; then
    .venv/bin/python -m pip install -e '.[dev]'
fi
