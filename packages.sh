#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p build/packages
python -I -m build --outdir build/packages sdk
python -m twine check --strict build/packages/*.whl build/packages/*.tar.gz
tsc --target es2022 --module commonjs --strict --declaration --outDir sdk/dist sdk/client.ts
(cd sdk && npm pack --ignore-scripts --pack-destination ../build/packages)
python -m pip install --no-deps --target build/python-check --upgrade build/packages/*.whl
PYTHONPATH=build/python-check python -c "from rattle_agent_runtime import Client; assert Client('x').url.endswith('/v1/admit')"
npm install --prefix build/npm-check --ignore-scripts --no-audit --no-fund build/packages/*.tgz
node -e 'const {Client}=require("./build/npm-check/node_modules/rattle-agent-runtime"); new Client("x")'
