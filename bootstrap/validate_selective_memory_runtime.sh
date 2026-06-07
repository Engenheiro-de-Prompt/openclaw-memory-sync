#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLUGIN_DIR="$ROOT_DIR/plugins/atlas-selective-memory-sync"
DB="$(mktemp -u /tmp/atlas-selective-memory-XXXXXX.sqlite3)"

python3 -m unittest discover -s "$ROOT_DIR/tests/selective_memory"
python3 "$PLUGIN_DIR/selective_memory.py" --db "$DB" --namespace "user:test/project:selective-memory" demo

rm -f "$DB"
echo "selective memory runtime validated"
