#!/usr/bin/env bash
# Local dev. Requires COMMANDCODE_API_KEY in the environment for model phrasing;
# without it the product still answers from the deterministic composer.
set -euo pipefail
cd "$(dirname "$0")"
[ -f data/ledger.tsv ] || python3 tools/prepare_ledger.py
exec "${PYTHON:-python3}" -m uvicorn erudite_v1.app:app --host "${HOST:-127.0.0.1}" --port "${PORT:-8000}" --reload
