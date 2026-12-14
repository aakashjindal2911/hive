#!/bin/zsh
cd "${0:A:h}" || exit 1
mkdir -p .tmp
export TMPDIR="$PWD/.tmp"
opts=()
if ! venv/bin/python -c 'from hive.config import load; raise SystemExit(not bool(load().api_key))'; then
  opts+=(--demo)
fi
exec venv/bin/python app.py --port 5050 "${opts[@]}"
