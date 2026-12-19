#!/usr/bin/env bash
# Read-only checks for a new project before the first local Terraform plan.
set -euo pipefail

stop() { echo "$*" >&2; exit 1; }
project=${TF_VAR_project_id:?Set TF_VAR_project_id to the dedicated Suscine project ID}
[[ $project =~ ^[a-z][a-z0-9-]{4,28}[a-z0-9]$ ]] || stop "Invalid project ID"
command -v gcloud >/dev/null || stop "Install the Google Cloud CLI first"
command -v terraform >/dev/null || stop "Install Terraform first"

export CLOUDSDK_CORE_DISABLE_PROMPTS=1
account=$(gcloud auth list --filter=status:ACTIVE --format='value(account)')
[[ -n $account ]] || stop "Sign in with gcloud auth login"
echo "Checking project $project as $account"
gcloud auth application-default print-access-token >/dev/null ||
  stop "Check Application Default Credentials for Terraform"

state=$(gcloud projects describe "$project" --format='value(lifecycleState)')
[[ $state == ACTIVE ]] || stop "The project is not active"
billing=$(gcloud billing projects describe "$project" --format='value(billingEnabled)')
[[ $billing == True || $billing == true ]] || stop "Check the project's billing account"

services=$(gcloud services list --enabled --project="$project" --format='value(config.name)')
for api in serviceusage.googleapis.com storage.googleapis.com; do
  grep -Fxq "$api" <<<"$services" || stop "Missing required API: $api"
done

buckets=$(gcloud storage buckets list --project="$project" --format='value(name)')
if grep -Fxq -e "$project-suscine-tfstate" -e scin-prod-tfstate -e scin-dev-tfstate <<<"$buckets"; then
  stop "State bucket already exists. Review the existing backend before continuing."
fi

echo "Project checks passed. Confirm the budget, owner credentials and region before planning."
