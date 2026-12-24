#!/bin/bash
# Offline test entry point for the OSS Scanner image.
# Starts a throwaway PostgreSQL 16 cluster on a Unix socket so the team tests
# run instead of being skipped, then runs the same suite as check.yml.
set -euo pipefail
cd /src
pg=/usr/lib/postgresql/16/bin
data=$(mktemp -d /tmp/pgdata.XXXXXX)
sock=$(mktemp -d /tmp/pgsock.XXXXXX)
"$pg/initdb" -D "$data" -U postgres --auth=trust -E UTF8 >/dev/null
"$pg/pg_ctl" -D "$data" -o "-k $sock -c listen_addresses=''" -w -s start
trap '"$pg/pg_ctl" -D "$data" -m immediate -s stop || true' EXIT
"$pg/createdb" -h "$sock" -U postgres lab
export RATTLE_TEST_DATABASE_URL="postgresql://postgres@/lab?host=$sock"
export PATH="$pg:$PATH"
if [ "$#" -gt 0 ]; then
    exec "$@"
fi
./check.sh | tee /tmp/results.txt
diff -u VERIFICATION.txt /tmp/results.txt
