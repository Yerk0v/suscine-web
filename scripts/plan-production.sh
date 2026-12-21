#!/usr/bin/env bash
# Read the operator's interval and prepare a plan for manual review.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../infra/production"
interval=$(gh variable get SUSCINE_WORKER_INTERVAL_MINUTES --env production --json value --jq .value)
if [[ ! $interval =~ ^[1-9][0-9]*$ ]]; then
  echo "SUSCINE_WORKER_INTERVAL_MINUTES must be a positive integer." >&2
  exit 1
fi
echo "Planning production with a worker interval of $interval minutes."
terraform plan -input=false -var-file=production.tfvars \
  -var="worker_interval_minutes=$interval" -out=production.tfplan
