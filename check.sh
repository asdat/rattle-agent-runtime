#!/bin/sh
set -eu
cd "$(dirname "$0")"
python build.py
python -m proof.verify
python -m proof.proxy
python -m proof.recovery
python -m proof.team
python -m proof.mutations
tsc --target es2022 --module commonjs --strict --outDir build sdk/client.ts
python -m unittest discover -v
