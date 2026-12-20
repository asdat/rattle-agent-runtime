#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3.12 -m venv .venv
.venv/bin/python -m pip install 'mcp==2.4.0' 'PyYAML==6.0.5'
.venv/bin/python build.py
if [ ! -e local/proxy.db ]; then
  .venv/bin/python gateway.py init examples/firewall.json
fi
.venv/bin/python gateway.py verify
.venv/bin/python examples/connect.py
