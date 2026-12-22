#!/usr/bin/env bash
# The local path reads the same environment variables as the protected workflow.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
exec python3 scripts/production.py
