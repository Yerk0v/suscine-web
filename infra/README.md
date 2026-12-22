# Terraform for Suscine

Suscine still runs locally. You can develop and test the application without
a Google Cloud account. Bootstrap defines a private state bucket, service
accounts and GitHub federation. Applying the defaults leaves GitHub access
disabled. The [release image workflow](../docs/releases.md#publish-a-release-image)
also requires explicit activation. It does not deploy Cloud Run.

Terraform records the resources it manages in a state file. The two roots
share one bucket and keep separate state paths.

| Root | GCS prefix | Purpose |
| --- | --- | --- |
| `infra/bootstrap` | `suscine/bootstrap` | State bucket, service accounts and federation |
| `infra/production` | `suscine/production` | Artifact Registry, Firestore, optional Cloud Run, Scheduler and Secret Manager |

The prefixes separate Terraform operations. They do not grant or restrict
access. Keep state access with the infrastructure owner. Keep mail passwords
and other secret values out of Terraform inputs, plans, outputs and Git.

## Environment names

The [naming module](names/main.tf) uses `scin-dev` and `scin-prod`.
Keep a separate project, checkout and state bucket for each environment.
The same two Terraform roots run in both. Set `TF_VAR_environment=dev`
for development or `TF_VAR_environment=prod` for production (the default).
Keep this setting for both roots. Never change environments in a checkout
that already points at another environment's state.

| Resource | Development | Production |
| --- | --- | --- |
| State bucket | `scin-dev-tfstate` | `scin-prod-tfstate` |
| Image repository | `scin-dev` | `scin-prod` |
| Viewer | `scin-dev-web` | `scin-prod-web` |
| Worker | `scin-dev-worker` | `scin-prod-worker` |
| Schedule | `scin-dev-hourly` | `scin-prod-hourly` |

Firestore uses `(default)` in each project. New service accounts and pools
use the environment prefix. The original production project
`suscine-side-project` keeps its existing `suscine-*` identities to avoid
replacement. The GitHub release workflow publishes to production only.
Cloud Storage names are global. Check availability before bootstrapping.

### Move the original production state

Use the original checkout connected to the existing bucket. Pause other
Terraform operations until both roots are verified. Keep private backups
of both states and discard any plans saved before this migration.

1. From the repository root, set `TF_VAR_project_id=suscine-side-project`
   and `TF_VAR_environment=prod` in the environment. Confirm both backends
   still point at `suscine-side-project-suscine-tfstate`. Run
   `terraform -chdir=infra/bootstrap init -lockfile=readonly` with the
   existing backend to load the local module.
2. Review the bootstrap plan. Expect one new bucket and an address move
   to `google_storage_bucket.state["previous"]`. Stop if any existing resource
   changes or is destroyed. Apply only the approved bootstrap plan.
3. Check the new bucket is empty. For each root, run the corresponding
   [migration](https://developer.hashicorp.com/terraform/cli/commands/init#backend-initialization)
   below. Confirm copying only into the expected empty prefix.

```bash
terraform -chdir=infra/bootstrap init -migrate-state -backend-config=bucket=scin-prod-tfstate
terraform -chdir=infra/production init -migrate-state -backend-config=bucket=scin-prod-tfstate
```

4. Compare state lineages, resources and outputs against the backups.
   Expect no bootstrap changes and regenerate the production plan. If the
   production state was empty, verify it remains empty. Keep the old bucket
   protected for recovery. Point all future checkouts at the new bucket.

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

## Who can deploy?

The original production project uses these four bootstrap accounts.

| Account | Intended use |
| --- | --- |
| `suscine-deployer` | Publish an image and update the service and job |
| `suscine-web` | Run the viewer |
| `suscine-worker` | Run a single collection and delivery cycle |
| `suscine-scheduler` | Trigger the worker job |

Bootstrap grants none of these accounts project roles, state access or
permissions on application resources. The production root grants the
deployer write access to the Suscine image repository and the viewer and
worker access to the application database. Keep the state
bucket and identity policy under owner control. The optional
[settings workflow](#enable-the-settings-workflow) has a separate identity.

### GitHub Workload Identity Federation

[Google Cloud federation](https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines)
lets a job exchange a GitHub OIDC token for short-lived credentials.
No service account key files are needed. The [provider](bootstrap/identity.tf)
is disabled by default and the impersonation binding is absent. If enabled,
this release pool grants `roles/iam.workloadIdentityUser` only on the deployer.
The trust condition checks these [GitHub claims](https://docs.github.com/en/actions/reference/security/oidc)
together.

- Repository ID `1495682712` and owner ID `71664180` identify
  `Yerk0v/suscine-web`. Recheck these after a rename or transfer.
- The job must use the `production` environment on a `release` event.
- The ref must be a numeric version tag such as `refs/tags/v0.4.0`.
- The workflow must be `.github/workflows/deploy.yml` in this repository
  at that same ref.

The condition checks the event name and tag format. It cannot establish
that the commit passed review. Before enabling federation, the owner should
protect release tags, configure the GitHub `production` environment with
the owner as its sole required reviewer, and review the image workflow.
It selects published releases, verifies the tag against `main` history
and grants `id-token: write` only to the protected job. Current PR checks
have read-only repository permissions.

Leave `enable_github_deployments` false until those controls are in place.
When ready, review a separate owner-run bootstrap plan with the variable
set to true. Expect the provider to become enabled and one binding on the
deployer. The `github_provider` and `service_accounts` outputs identify the
provider and accounts for the workflow. Setting the variable back to false
and applying disables the provider and removes the binding.

## Before the first cloud plan

Use a dedicated [Google Cloud project](https://console.cloud.google.com/projectcreate).
Record its project ID separately from its display name and numeric project
number. Check the intended billing account before linking it.

1. In [Billing budgets](https://console.cloud.google.com/billing/budgets),
   scope a monthly budget to this project. Start with US$10 or the equivalent
   in your billing currency. Set actual-spend alerts at 25%, 50%, 75%, 90%
   and 100%. Check who receives the alerts and how credits affect them.
   [Budget alerts](https://docs.cloud.google.com/billing/docs/how-to/budgets)
   can be delayed and do not stop spending.
2. Review the chosen region and check that Service Usage and Cloud Storage
   are enabled. Confirm this project has no existing Suscine state or
   conflicting default Firestore database.
3. Install Terraform and the [Google Cloud CLI](https://docs.cloud.google.com/sdk/docs/install-sdk).
   Sign in as the owner for both CLI commands and Terraform. Run from the
   repository root, replacing the sample ID with the actual project ID.

```bash
export TF_VAR_project_id="your-project-id"
gcloud auth login
gcloud auth application-default login
scripts/check-bootstrap.sh
```

The [read-only check](../scripts/check-bootstrap.sh) displays the active
CLI account and target project. It verifies that Terraform's Application
Default Credentials can produce a token, checks project status, billing
and required APIs, and looks for the expected state bucket in this project.
It cannot verify that both identities match, prove write permissions, check
your budget or guarantee global bucket name availability. If the bucket
exists, inspect [existing state](#existing-bucket-or-another-checkout)
before making changes. No infrastructure is created by this check.

## First cloud setup for the owner

**The following steps create billable storage when applied.** Use them once
for an approved project with billing, Service Usage and Cloud Storage enabled.
The owner needs permission to enable APIs and manage the bucket, service
accounts and workload identity pool. First check
the project, permissions and intended region. The default is
[Santiago](https://docs.cloud.google.com/storage/docs/locations)
(`southamerica-west1`). The bucket name uses the environment prefix.
Changing its name or location later can require replacement.

The [GCS backend](https://developer.hashicorp.com/terraform/language/backend/gcs)
requires an existing bucket. Start with local state only when there is no
existing Suscine bootstrap state. Use a clean checkout and keep the same shell
from the [project checks](#before-the-first-cloud-plan).

```bash
cd infra/bootstrap
cp local_override.tf.example local_override.tf
terraform init -lockfile=readonly
terraform plan -out=bootstrap.tfplan
```

Review the saved plan. With the defaults, expect these resources and no
deletions.

- One versioned bucket with uniform access and public access prevention.
- Four API registrations for Resource Manager, IAM, Service Account
  Credentials and Security Token Service. Removing these registrations
  from Terraform leaves the APIs enabled.
- Four service accounts, one dedicated identity pool and one disabled
  GitHub provider. There should be no impersonation grant.

If the plan differs, stop and check the project and existing resources.
When ready, apply the reviewed plan and verify the bucket name.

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
`google_storage_bucket.state`, the identity resources and a plan with no changes. If migration fails,
preserve the local state and resolve the backend error before retrying.
Do not recreate the bucket. Remove the saved plan after verification.

## Existing bucket or another checkout

From the repository root, set `TF_VAR_project_id` for the same project.
Use the normal GCS backend without the initial local override.

```bash
bucket="scin-${TF_VAR_environment:-prod}-tfstate"
terraform -chdir=infra/bootstrap init -backend-config="bucket=$bucket"
terraform -chdir=infra/bootstrap state list
terraform -chdir=infra/production init -backend-config="bucket=$bucket"
```

GCS supports state locking. Leave locking enabled and let ongoing operations
finish before retrying a locked operation. Object versioning retains earlier
state versions, which consume storage. Review retention as usage grows.

## Production database

The [database configuration](production/firestore.tf) enables the Firestore
API and creates a Native mode database named `(default)` with deletion
protection in [Santiago](https://docs.cloud.google.com/firestore/native/docs/locations)
by default. Use a dedicated project. Before applying, check for an existing
default database and confirm its location. If one exists, stop and review
ownership, data and Terraform import options before proceeding.

The plan also adds two [conditional IAM grants](https://docs.cloud.google.com/firestore/native/docs/manage-databases#configure_access_permissions_for_each_database).
The viewer and worker each receive `roles/datastore.user` on this database.
Both can read and write all application documents. The scheduler and deployer
receive no database grant here. Check inherited permissions separately.
Mock tests check the plan. Verify actual access with each runtime identity
before enabling collection. See [storage selection](../docs/reference.md#firestore-storage)
for the CLI and local tests.

## Production image repository

The [registry configuration](production/registry.tf) defines one standard
Docker repository named `scin-prod` in production. The default [location](https://docs.cloud.google.com/artifact-registry/docs/repositories/repo-locations)
is Santiago. Use the same project ID as bootstrap. If you chose a different
region, set `TF_VAR_region` consistently for both roots.

The production plan should enable the Artifact Registry API, create the
repository and add one [repository-level writer grant](https://docs.cloud.google.com/artifact-registry/docs/access-control)
for `suscine-deployer`. It derives the service account email from the project
ID and the bootstrap account name. It does not read privileged bootstrap
state. Complete bootstrap first so the account exists. The viewer, worker
and scheduler receive no registry grants here. Check inherited project
permissions separately before publishing.

The owner can review the production plan after initializing the GCS backend.
Run from the repository root. These commands need the approved project and
credentials. Routine local validation uses `scripts/test-terraform.sh` instead.

```bash
terraform -chdir=infra/production plan
```

After a future approved apply, `terraform -chdir=infra/production output -raw image`
will return the shared image path, for example
`southamerica-west1-docker.pkg.dev/demo-cinema/scin-prod/app`.

Use a unique release tag such as `v0.4.0`. With
[immutable tags](https://docs.cloud.google.com/artifact-registry/docs/repositories/create-repos),
a tag stays bound to its original digest. On a retry, verify and reuse the
published digest. Roll back by deploying an earlier digest to both the
viewer and worker. Avoid a moving `latest` tag. Terraform deletion protection
is enabled. Tagged releases will accumulate, so review storage use before
increasing release frequency.

## Private Cloud Run trial

Leave `image_digest` unset for the initial production plan. This skips the
Cloud Run API, service and job so the registry can exist before the first
image is published. The [image workflow](../docs/releases.md#publish-a-release-image)
publishes a release separately. Terraform remains owner-managed.

After publication, verify the repository and commit in the workflow summary.
Set `TF_VAR_image_digest` to just the `sha256:` prefix and 64 hexadecimal
characters after the `@` in the approved image reference. Review
`terraform -chdir=infra/production plan` with the same project and region.
Expect the Run, Scheduler and Secret Manager APIs, one service and one
job on the same digest, a paused schedule and two empty SMTP secrets.
Keep supplying the digest on subsequent plans. Removing it requests deletion
of protected resources. To roll back, plan with the previous compatible digest.

The [Cloud Run configuration](production/cloud_run.tf) keeps the
[invoker IAM check](https://docs.cloud.google.com/run/docs/securing/managing-access)
enabled by default and adds no viewer invocation grants. The viewer has an internet-reachable
endpoint that requires authorization. Review inherited access before the trial.

| Runtime | Initial settings |
| --- | --- |
| `scin-prod-web` | 0–2 instances, 1 CPU and 512 MiB each. Listens on port 8080 and checks Firestore at `/readyz` during startup. |
| `scin-prod-worker` | One manual task in `--plan` mode, 1 CPU, 2 GiB, 15-minute timeout and zero retries. Uses the image's virtual display. |

Provisioning does not execute the job. Both commands use the project's
default Firestore database with separate runtime identities. Email and
scheduling stay off. The initial job lists planned lookups without opening
a cinema site, saving schedules or sending mail. Check anonymous access is
denied and verify the viewer with an authorized identity before the
[controlled trial](../docs/architecture.md#how-to-validate-the-migration).

## Public HTTPS viewer

Use a release containing `serve --cloud`. Images through v0.5.0 do not
recognize this option. Keep the current image digest, chain flags and
worker network settings explicit on every plan, updating the digest when
deploying the new release. Keep `mail = null` and `enable_schedule = false`
during both stages.

1. Deploy the compatible release privately with `public_viewer = false`.
   Verify all traffic goes to the new revision and check for tagged URLs
   pointing to older revisions. Remove any such tags before opening access.
   Through the authorized proxy, check the catalog and open a movie.
   Times should appear without an email field. Expect 403 on
   `POST /subscriptions` and 404 on `GET /api/schedules` and `POST /api/token`.
2. Review a second plan with `public_viewer = true`. Expect only the web
   service's [invoker IAM check](https://docs.cloud.google.com/run/docs/authenticating/public)
   to change. After approval and apply, open the service's HTTPS URL in
   a signed-out browser and repeat the checks. Public requests can incur
   Cloud Run and Firestore costs. Monitor usage before sharing the URL.

Existing alert links work with their individual tokens. Anyone with the
private link can manage that alert. Keep links out of logs and screenshots.
When enabling [email](#email-and-scheduling) separately, use the verified HTTPS origin
for both senders. Never derive links from incoming request headers.

To close access, restore `public_viewer = false` and verify anonymous
requests are denied before rolling back the image. For a rollback to
v0.5.0 or earlier, also restore its matching private Terraform configuration.

## Cinema chains

Production Terraform defaults to `enable_cinemark = true` and
`enable_cinepolis = false`. The viewer and worker receive the same flags.
Deploy an image that supports these settings before relying on them.
Older releases through v0.4.2 ignore the flags. Keep the scheduler paused
during rollout and rollback, and verify the worker plan before enabling it.

The flags control catalog visibility, new subscriptions, edits, worker
lookups and notification delivery. Existing private links still allow
viewing and cancellation. Re-enabling a chain preserves its saved alerts,
suspensions and cooldowns. Review pending deliveries before enabling mail.

A successful browser fixture test checks the runtime and parsing only.
Before live collection, review provider access and
[Cloud Run outbound networking](https://docs.cloud.google.com/run/docs/configuring/static-outbound-ip).
Google advises against scraping through its shared address pool.

## Dedicated worker egress

The default `enable_worker_egress = false` keeps the job in `--plan` mode.
Terraform rejects scheduled collection in this mode. Do not override the
job arguments to collect through the shared Cloud Run IP pool.

After reviewing provider access, select an image with chain controls.
Keep the same project, region and image digest in the production plan.
For a manual Cinemark trial use these Terraform variables.

```hcl
enable_worker_egress = true
enable_cinemark      = true
enable_cinepolis     = false
enable_schedule      = false
```

Keep `mail` unset. Review the plan before applying. Expect a custom VPC,
a regional /26 subnet, Cloud Router, one external IPv4 address, Public NAT
and management of the Compute Engine API. Only the job uses
[Direct VPC egress](https://docs.cloud.google.com/run/docs/configuring/vpc-direct-vpc).
All its outbound traffic goes through the VPC. NAT uses the reserved address
for public internet connections. Google APIs can use Private Google Access.
The viewer keeps its own network configuration. Check the address with
`terraform -chdir=infra/production output -raw worker_egress_ip`.

Enabling egress changes the job to `worker --once`. **A manual execution
can collect and write schedules even when email is off.** Check the planned
lookups first. Stop on access denials. A stable IP does not guarantee access.

[Public NAT pricing](https://cloud.google.com/nat/pricing) includes an hourly
charge per IP, gateway usage, data processing and applicable data transfer.
The Cloud Run spending cap excludes these charges. Keeping the address
for 730 hours at USD 0.005 per hour costs USD 3.65 before other charges.
Keep the egress flag in subsequent plans to retain the address.

To pause runs and retain the IP, turn off scheduling and leave egress enabled.
To release the address, stop executions, disable scheduling and set
`enable_worker_egress = false`. Review removal of the networking resources.
If Google still holds an internal Cloud Run address, [allow one to two
hours](https://docs.cloud.google.com/run/docs/configuring/vpc-direct-vpc#cannot-delete-subnet)
and review a fresh plan to finish removal. The Compute Engine API stays enabled.

## Email and scheduling

The first image plan keeps both switches off. After manual testing, review
each change separately. Keep the approved image digest in every plan.

### Email

The [mail configuration](production/mail.tf) creates two empty secrets with
automatic replication and deletion protection. Leave `mail` unset until
the owner is ready to test real email.

1. In Secret Manager, add the Gmail address to `scin-prod-smtp-username` and
   the app password to `scin-prod-smtp-password` as separate versions.
   Keep both values out of Git, Terraform and shell history.
2. Verify the intended tester can open the trusted viewer origin. The
   private trial still requires Cloud Run authorization. Review existing
   confirmed alerts and pending deliveries before enabling either sender.
3. Set `mail` using only the HTTPS origin and the two numeric version IDs.
   The following example uses placeholders.

```hcl
mail = {
  public_url       = "https://alerts.example.org"
  username_version = "2"
  password_version = "7"
}
```

Both runtime accounts get Secret Accessor on the two secrets. Cloud Run
[loads the pinned versions](https://docs.cloud.google.com/run/docs/configuring/services/secrets)
as environment variables. The viewer sends confirmations immediately on
signup. The worker sends matches when invoked with dedicated egress enabled. Keep scheduling off while
checking one test address. To rotate, update the version IDs and verify
both senders before disabling old versions. To disable email, set `mail`
back to `null` and review removal of the grants, variables and send flags.

### Worker schedule

The [scheduler](production/scheduler.tf) uses [São Paulo](https://docs.cloud.google.com/scheduler/docs/locations)
for the trigger and targets the worker in the application region. It starts
paused with no invocation grant. Check inherited IAM permissions separately.

After the controlled trial, keep `enable_worker_egress = true`. Setting
`enable_schedule = true` grants
`suscine-scheduler` the invoker role on the worker job and resumes the
[OAuth trigger](https://docs.cloud.google.com/run/docs/execute/jobs-on-schedule)
at the top of each UTC hour by default. Scheduler retries are disabled. Check the
worker execution logs for completion, since a successful trigger only
confirms that Cloud Run accepted the request.

Set `enable_schedule = false` to pause future triggers and remove the grant.
An execution already in progress can finish. Disabling email alone still
allows collection.

#### Change the production interval

Go to **GitHub → Settings → Environments → production → Environment variables**.
Set `SUSCINE_WORKER_INTERVAL_MINUTES` to `30` for minutes 00 and 30, or
`60` to return to hourly runs. Longer options are 120, 180, 240, 360, 480,
720 and 1440 minutes, starting at midnight UTC. The `-hourly` job ID stays
the same. Thirty minutes doubles scheduled starts from 24 to 48 per day.

Editing a variable alone does nothing to GCP. Use the manual workflow or
the local planner below. Both evaluate **all seven settings** together.
No new application image is needed for a settings change.

| Production variable | Initial value | Effect |
| --- | --- | --- |
| `SUSCINE_WORKER_INTERVAL_MINUTES` | `60` | Cloud Scheduler frequency. Local `--interval` is independent. |
| `SUSCINE_ENABLE_SCHEDULE` | `true` | False pauses future starts and removes the scheduler invocation grant. |
| `SUSCINE_ENABLE_CINEMARK` | `true` | Include Cinemark in the catalog and worker. |
| `SUSCINE_ENABLE_CINEPOLIS` | `false` | Keep off until cloud collection is validated. |
| `SUSCINE_ENABLE_EMAIL` | `true` | False closes cloud signups, stops sending and removes the four SMTP access grants. |
| `SUSCINE_WORKER_MAX_REQUESTS` | `1000` | Positive browser request budget per chain per cycle. |
| `SUSCINE_WORKER_LOOKAHEAD_DAYS` | `7` | 1–14 days including today for any-date alerts. Explicit date ranges keep their dates. |

Use lowercase `true` or `false`. Pausing the worker leaves confirmations on
when email is enabled. Turning email off leaves collection running when
scheduling is enabled. Check pending deliveries before turning email back on.

#### Enable the settings workflow

The owner performs this setup once after the workflow reaches `main` and
a reviewed release tag. Keep the release protections described above,
including the sole required reviewer and no administrator bypass.
The owner must be able to approve their own runs.

1. Review [the separate settings identity](bootstrap/settings.tf). Initialize
   the existing production bootstrap backend and retain the original deployment
   flag. Run from the repository root.

   ```sh
   terraform -chdir=infra/bootstrap plan -var=project_id=suscine-side-project \
     -var=enable_github_deployments=true -var=enable_github_settings=true \
     -out=settings-bootstrap.tfplan
   ```

2. Expect a new pool, provider, account, custom roles and IAM grants.
   [Cloud Scheduler permissions](https://docs.cloud.google.com/scheduler/docs/access-control#project-level_iam_management)
   to pause and update jobs apply project-wide. Keep the project dedicated.
   Resource bindings allow runtime updates and policy changes on the worker
   job and two SMTP secrets. Treat this identity as privileged. It can act
   as runtime accounts and write production state. Its bucket condition
   allows listing names and limits object access to the production prefix.
   The image publisher cannot impersonate it.
3. After review, apply the saved bootstrap plan. Copy the
   `settings_provider` output to the `GCP_SETTINGS_WIF_PROVIDER` variable
   in the GitHub `production` environment. Keep both bootstrap switches
   true on later plans. To disable settings automation, set only
   `enable_github_settings` to false and review the removal plan.

#### Run a settings change

Open **Actions → Configure production → Run workflow** and select a
reviewed numeric release tag containing the workflow. The default branch
and v0.6.0 cannot run this workflow. Alternatively, use
`gh workflow run configure.yml --ref "$tag" -f apply=false` with the tag
in `$tag`. Start with a preview. The owner approves access to the protected
environment for the plan. Review the Terraform diff in the plan job log.

To request an apply, run with the checkbox selected or `-f apply=true`.
After the plan finishes, review it before approving the second job.
A no-change plan skips apply. The runner creates a fresh plan and checks
that its inputs and changes match the reviewed fingerprint before applying
it. A mismatch requires a new run. No state or plan files are uploaded
as artifacts. Check the next trigger and the worker logs after applying.

#### Local settings plan

With the existing production backend initialized, Google credentials and
GitHub CLI access to environment variables, run `scripts/plan-production.sh`.
It reads the same seven variables. For a frequency change, expect only an
in-place change to the Scheduler job. If the plan has changes and matches
your intent, apply the reviewed file and discard it after use.

```sh
terraform -chdir=infra/production apply settings.tfplan
gcloud scheduler jobs describe scin-prod-hourly --location=southamerica-east1 \
  --project=suscine-side-project --format='value(state,schedule,scheduleTime)'
```

The [planner](../scripts/production.py) preserves the shared image digest
and viewer access from state. It expects the existing dedicated worker
network, the Cloud Run URL and reviewed SMTP version pins. Update those
pins during a credential rotation, including when email is off. Only
Secret Manager holds the credentials. Handle image upgrades, networking,
domain changes and secret rotation with a separate owner-reviewed
infrastructure plan. Plain Terraform commands do not load GitHub variables.
