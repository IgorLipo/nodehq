#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

# nodehq.config reads .env, including NODEHQ_HOST and NODEHQ_PORT.
if [[ -x .venv/bin/python ]]; then
  exec .venv/bin/python -m nodehq "$@"
fi
exec python3 -m nodehq "$@"
