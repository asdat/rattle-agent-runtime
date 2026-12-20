#!/bin/sh
set -eu
cd "$(dirname "$0")"
root=$(cd "${RATTLE_HOME:?Point RATTLE_HOME at the directory containing bootstrap.sh}" && pwd)
test -x "$root/build/rattle" || { echo "Bootstrap Rattle first" >&2; exit 1; }
mkdir -p build/native
cp "$root/tests/outside/.bazelversion" build/native/
printf 'bazel_dep(name="rattle")\nlocal_path_override(module_name="rattle", path="%s")\n' "$root" > build/native/MODULE.bazel
printf 'try-import %s/user.bazelrc\n' "$root" > build/native/.bazelrc
for app in retry breaker dedup secret sandbox workflow quorum firewall decision quota audit delegation escalation transaction multiagent recovery; do
    mkdir -p "build/native/$app/src"
    mkdir -p "build/native/$app/proofs"
    cp "$app/proofs/Lib.antt" "build/native/$app/proofs/"
    cp "$app/BUILD.bazel" "build/native/$app/"
    cp "$app/src/lib.rt" "build/native/$app/src/"
done
cd build/native
bazel build //retry:retry //breaker:breaker //dedup:dedup //secret:secret //sandbox:sandbox //workflow:workflow //quorum:quorum //firewall:firewall //decision:decision //quota:quota //audit:audit //delegation:delegation //escalation:escalation //transaction:transaction //multiagent:multiagent //recovery:recovery
