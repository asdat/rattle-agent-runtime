#!/usr/bin/env bash
# Synthetic role containers for the image build. No credentials or external services.
set -euo pipefail
revision=${EXPECTED_REVISION:-${GITHUB_SHA:?}}
work=$(mktemp -d)
echo '{"api1":"api","api2":"api","worker":"worker","operator":"operator","approvals":"approvals"}' >"$work/roster.json"
for instance in api1 api2 worker operator approvals; do
  role=$(jq -er --arg name "$instance" '.[$name]' "$work/roster.json")
  docker run --rm --network none --entrypoint python "$PILOT_IMAGE" -m team.version "$revision" report "$role" "$instance" >>"$work/reports.jsonl"
done
python3 -m team.version "$revision" compare "$work/roster.json" "$work/reports.jsonl"
