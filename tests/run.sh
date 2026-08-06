#!/usr/bin/env bash
#
# Run the unit test suite. No third-party test runner is required: the suite
# uses only the standard library, so it runs anywhere the translator runs.

set -euo pipefail

readonly ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

PYTHONPATH="${ROOT}/src" exec python3 -m unittest discover \
    --start-directory "${ROOT}/tests" \
    --top-level-directory "${ROOT}/tests" \
    "$@"
