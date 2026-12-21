#!/usr/bin/env bash
# GitHub-hosted runner only. Never use a caller's kubeconfig.
set -euo pipefail
test "${RUNNER_ENVIRONMENT:-}" = github-hosted
work=$(mktemp -d)
export KUBECONFIG="$work/config"
kind create cluster --name rattle-test --wait 120s
trap 'kind delete cluster --name rattle-test' EXIT
test "$(kubectl config current-context)" = kind-rattle-test
image=$(helm template pilot deploy/chart | awk '/^ +image: / {gsub(/"/,"",$2);print $2}')
[[ "$image" =~ ^ghcr.io/asdat/rattle-agent-runtime@sha256:[0-9a-f]{64}$ ]]
docker pull "$image"
test "$(docker image inspect "$image" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')" = "$EXPECTED_REVISION"
python3 deploy/init.py
# Random values in this new throwaway fixture only.
source local/pilot/compose.env
kubectl create secret generic rattle-team --from-file=local/pilot/identities.json \
  --from-literal=dsn="postgresql://rattle_api:$DB_APP@db/firewall"
kubectl run db --image=postgres:16 --env=POSTGRES_DB=firewall --env=POSTGRES_USER=postgres \
  --env=POSTGRES_PASSWORD="$DB_ADMIN" --env=APP_PASSWORD="$DB_APP"
kubectl expose pod db --port=5432
kubectl wait --for=condition=Ready pod/db --timeout=150s
for i in {1..60}; do
  if kubectl exec db -- pg_isready -h 127.0.0.1 -U postgres -d firewall; then break; fi
  sleep 1
done
kubectl exec db -- mkdir -p /opt/rattle
kubectl exec -i db -- sh -c 'cat >/opt/rattle/schema.sql' <team/schema.sql
kubectl exec -i db -- sh <deploy/db-init.sh
kubectl run planner --image="$image" --env="RATTLE_DATABASE_URL=postgresql://postgres:$DB_ADMIN@db/firewall" --command -- sleep 600
kubectl wait --for=condition=Ready pod/planner --timeout=150s
policy() { kubectl exec planner -- python -m team.policy "$@"; }
digest=$(policy plan examples/policy-bundle.json | jq -er .digest)
policy apply examples/policy-bundle.json --digest "$digest"
kubectl delete pod planner --wait=true --grace-period=1
helm install pilot deploy/chart --wait --timeout 180s
pods() { kubectl get pods -l app.kubernetes.io/instance=pilot -o json | jq -r '.items[]|select(.metadata.deletionTimestamp==null and .status.containerStatuses[0].ready)|.metadata.name'; }
mapfile -t pair < <(pods)
test "${#pair[@]}" = 2
reference=$(docker run --rm --network none --entrypoint python "$image" -m team.version "$EXPECTED_REVISION" report api reference | jq -er .fingerprint)
probe() {
  report=$(kubectl exec "$1" -- python -m team.version "$EXPECTED_REVISION" report api "$1")
  test "$(jq -er .fingerprint <<<"$report")" = "$reference"
  test "$(kubectl get pod "$1" -o jsonpath='{.spec.containers[0].image}')" = "$image"
  kubectl exec -i "$1" -- python - "$2" <deploy/pod_probe.py
}
probe "${pair[0]}" admit
probe "${pair[1]}" deny
kubectl delete pod "${pair[0]}" --wait=true
kubectl rollout status deployment/pilot-api --timeout=120s
mapfile -t next < <(pods)
test "${#next[@]}" = 2
for pod in "${next[@]}"; do
  test "$pod" != "${pair[0]}"
  probe "$pod" inspect
done
kubectl get pods -l app.kubernetes.io/instance=pilot -o json | jq -e --arg image "$image" '
  [.items[]|select(.metadata.deletionTimestamp==null)|.status.containerStatuses[0]] |
  length==2 and all(.[]; .ready and (.imageID|endswith($image|split("@")[1])))'
echo "Two replicas, one grant, one denied replay and one replacement verified"
