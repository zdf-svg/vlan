#!/bin/sh
set -eu

cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  printf '%s\n' '需要先准备项目 Python 虚拟环境。' >&2
  exit 1
fi
exec .venv/bin/python -m backend.local_service "$@"
