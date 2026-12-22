#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -d .venv ]]; then
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt
fi
export MALLOC_ARENA_MAX=2
echo "本机打开 http://127.0.0.1:8765"
echo "其他机器访问 http://<这台机器的IP>:8765"
exec .venv/bin/python -m app.main
