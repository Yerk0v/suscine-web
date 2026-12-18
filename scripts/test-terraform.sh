#!/usr/bin/env bash
set -euo pipefail

terraform fmt -check -recursive infra
for root in infra/bootstrap infra/production; do
  terraform -chdir="$root" init -backend=false -input=false -lockfile=readonly
  terraform -chdir="$root" validate
done
terraform -chdir=infra/bootstrap test
