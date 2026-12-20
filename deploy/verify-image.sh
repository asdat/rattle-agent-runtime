#!/bin/sh
# Run only against the disposable Compose database created by the CI pilot.
set -eu
: "${PILOT_IMAGE:?select the image under test}"
revision=${EXPECTED_REVISION:-${GITHUB_SHA:?expected source revision}}
pilot() { docker compose --env-file local/pilot/compose.env -f deploy/compose.yaml "$@"; }
expected=$(docker image inspect "$PILOT_IMAGE" --format '{{.Id}}')
test "$(docker image inspect "$PILOT_IMAGE" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')" = "$revision"
test "$(docker inspect "$(pilot ps -q api)" --format '{{.Image}}')" = "$expected"
for module in team.worker team.receipts; do
    docker run --rm --entrypoint python "$PILOT_IMAGE" -m "$module" --help >/dev/null
done
docker run --rm --entrypoint python "$PILOT_IMAGE" -c "from team.approvals import from_env"
# Only mount fixtures. All runtime code, rules and dependencies come from the image.
pilot run -T --rm --no-deps -v "$PWD/tests:/app/tests:ro" --entrypoint sh admin -ec '
    export RATTLE_TEST_DATABASE_URL="${RATTLE_DATABASE_URL:?}"
    python -c "import unittest
suite = unittest.defaultTestLoader.loadTestsFromName(\"tests.test_team_receipts\")
result = unittest.TextTestRunner(verbosity=2).run(suite)
if result.testsRun < 5 or result.skipped or not result.wasSuccessful():
    raise SystemExit(1)"
'
