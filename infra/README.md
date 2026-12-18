# Terraform state for Suscine

Suscine still runs locally. You can develop and test the application without
a Google Cloud account. This first infrastructure change defines one state
bucket. It creates no application services, identities or deployment pipeline.

Terraform records the resources it manages in a state file. The two roots
share one bucket and keep separate state paths.

| Root | GCS prefix | Purpose |
| --- | --- | --- |
| `infra/bootstrap` | `suscine/bootstrap` | State bucket now, federation and IAM later |
| `infra/production` | `suscine/production` | Reserved for application infrastructure |

The prefixes separate Terraform operations. They do not grant or restrict
access. Keep state access with the infrastructure owner. Keep mail passwords
and other secret values out of Terraform inputs, plans, outputs and Git.

## Test without cloud credentials

Run from the repository root with Terraform 1.16.1, the version used in CI.

```bash
scripts/test-terraform.sh
```

This checks formatting, installs the locked provider, validates both roots
with backend initialization disabled and runs plans with a
[mock Google provider](https://developer.hashicorp.com/terraform/language/tests/mocking).
The first run downloads the provider. No cloud login or deployment is involved.
Commit the provider lockfile when deliberately updating dependencies.

## First cloud setup for the owner

**The following steps create billable storage when applied.** Use them once
for an approved project with billing and Cloud Storage enabled. First check
the project, permissions and intended region. The default is
[Santiago](https://docs.cloud.google.com/storage/docs/locations)
(`southamerica-west1`). The bucket name is derived from the project ID.
Changing its name or location later can require replacement.

The [GCS backend](https://developer.hashicorp.com/terraform/language/backend/gcs)
requires an existing bucket. Start with local state only when there is no
existing Suscine bootstrap state. Use a clean checkout, install the Google
Cloud CLI and authenticate with your owner account using Application Default
Credentials. Keep the same shell for the following steps.

```bash
gcloud auth application-default login
export TF_VAR_project_id="your-project-id"
cd infra/bootstrap
cp local_override.tf.example local_override.tf
terraform init -lockfile=readonly
terraform plan -out=bootstrap.tfplan
```

Review the saved plan. Expect one bucket in your project, versioning enabled,
uniform bucket-level access, public access prevention and no deletions.
If those details are wrong, stop and correct the configuration. When ready,
apply the reviewed plan and verify the bucket name.

```bash
terraform apply bootstrap.tfplan
bucket=$(terraform output -raw state_bucket)
echo "$bucket"
```

Remove only the temporary backend override. Keep the local state and its
backup private until you have verified the
[state migration](https://docs.cloud.google.com/docs/terraform/resource-management/store-state).

```bash
rm local_override.tf
terraform init -migrate-state -backend-config="bucket=$bucket"
terraform state list
terraform plan
```

Confirm the copy only for the intended empty destination. Expect
`google_storage_bucket.state` and a plan with no changes. If migration fails,
preserve the local state and resolve the backend error before retrying.
Do not recreate the bucket. Remove the saved plan after verification.

## Existing bucket or another checkout

From the repository root, set `TF_VAR_project_id` for the same project.
Use the normal GCS backend without the initial local override.

```bash
bucket="${TF_VAR_project_id:?Set TF_VAR_project_id first}-suscine-tfstate"
terraform -chdir=infra/bootstrap init -backend-config="bucket=$bucket"
terraform -chdir=infra/bootstrap state list
terraform -chdir=infra/production init -backend-config="bucket=$bucket"
```

The production root currently contains only its backend declaration. GCS
supports state locking. Leave locking enabled and let ongoing operations
finish before retrying a locked operation. Object versioning retains earlier
state versions, which consume storage. Review retention as usage grows.
