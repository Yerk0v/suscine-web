#!/usr/bin/env bash
set -euo pipefail

# Disposable Firestore emulator. No mounts, credentials or fixed host port.
image=gcr.io/google.com/cloudsdktool/google-cloud-cli@sha256:e2cd94932b8a7b9694b13be047dc85dbcba21ff5999bed023e937f36b601df2a
container=$(docker run --rm --init -d -p 127.0.0.1::8081 --entrypoint gcloud "$image" \
  --quiet --project=demo-suscine emulators firestore start --host-port=0.0.0.0:8081)
trap 'docker stop -t 3 "$container" >/dev/null' EXIT
FIRESTORE_EMULATOR_HOST=$(docker port "$container" 8081/tcp)
export FIRESTORE_EMULATOR_HOST
for attempt in {1..60}; do
  if curl --noproxy '*' -fs --max-time 2 "http://$FIRESTORE_EMULATOR_HOST/v1/projects/demo-suscine/databases/(default)/documents/schedules" >/dev/null; then
    if [[ ${1:-} == benchmark ]]; then
      shift
      uv run --locked --extra firestore python tests/test_load.py --firestore "$@"
      exit 0
    fi
    SUSCINE_TEST_FIRESTORE=1 uv run --locked --extra firestore pytest -q \
      tests/test_repository.py tests/test_email_limits.py tests/test_worker.py tests/test_load.py
    exit 0
  fi
  sleep 1
done
docker logs "$container"
exit 1
