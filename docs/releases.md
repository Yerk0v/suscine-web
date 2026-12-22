# Branches and releases

The owner reviews and merges every PR. Use [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/)
for commit subjects and PR titles. Follow [AGENTS.md](../AGENTS.md) for
local checks, identity and repository safety.

## First release

[v0.1.0](https://github.com/Yerk0v/suscine-web/releases/tag/v0.1.0)
is the first local MVP. The three long-lived branches started this
workflow at the same reviewed commit, `34fec6d`.

## Normal workflow

| Work | Branch from | PR target |
| --- | --- | --- |
| Feature, fix, CI or docs | `develop` | `develop` |
| Version and release notes | `develop` | `develop` |
| Freeze a candidate | `develop` | `release` |
| Candidate fixes | `release` | `release` |
| Promote the reviewed candidate | `release` | `main` |
| Urgent production fix | `main` | `main` from `hotfix/*` |

Use short-lived topic branches. Squashing an individual feature PR is fine.
Use merge commits for promotions and synchronization to preserve shared
history. Keep unrelated changes on `develop` while a candidate is being
tested. The shared `release` branch holds one candidate at a time. Git
cannot also use `release/X.Y.Z` under that name. Tags identify versions.

### Version policy

Use [Semantic Versioning](https://semver.org/). The public contract covers
documented CLI flags and outputs, HTTP routes and payloads, and exported
capture formats. Treat existing private alert links and stored data as
migration obligations. Document compatibility and rollback for changes.

- During 0.x development, use a patch for compatible fixes and the next
  minor for features or breaking changes. Flag breaking changes with
  `!` or a `BREAKING CHANGE:` footer and include migration notes.
- Use a candidate such as `1.0.0-rc.1` when testing a proposed stable
  contract. Declare 1.0.0 once that contract is documented and the
  owner is prepared to maintain backward compatibility.
- From 1.0.0 onward, bump major for incompatible changes, minor for
  compatible functionality or deprecations and patch for compatible fixes.
- Use the exact version in `pyproject.toml` and prefix Git tags with `v`.
  Never reuse a published version or move its tag.

### Release checklist

1. Review the diff since the preceding tag. Update the package version,
   run `uv lock` when changing it and prepare [release notes](../CHANGELOG.md).
   Record migration steps, limitations and rollback instructions.
2. Run the checks below. Let the owner merge the candidate
   into `release`, verify CI there and review the promotion PR to `main`.
3. Verify the exact merged commit passed CI. Create an annotated tag on
   that commit. Verify the tag workflow passes, then publish the GitHub
   release using the reviewed notes. Publishing requires owner authorization.
4. After promotion or a hotfix, synchronize `main` into `release`, then
   `release` into `develop` through PRs when there are differences. If a
   hotfix lands during testing, repeat verification on the updated candidate.
5. If a released fix is needed, ship a new patch. For future cloud
   deployments, restore the prior compatible image digest while preparing
   the fix. Review [operations](operations.md) before changing stored data.

## Reproduce CI

Use Python 3.12, uv, Google Chrome, Docker and Terraform 1.16.1. Run from the repository root.

```bash
scripts/test-terraform.sh
uv sync --locked --inexact
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
scripts/test-firestore.sh
uv run pytest -q tests/*chrome.py
docker compose -f compose.yaml config --quiet
docker compose -f compose.yaml -f compose.email.yaml config --quiet
docker build -t suscine:ci .
docker run --rm --init --network none suscine:ci worker --plan
docker run --rm --init --network none -i --entrypoint python suscine:ci - < tests/container_smoke.py
```

[CI](../.github/workflows/ci.yml) checks PRs to `main`, `develop` and
`release`, pushes to all three long-lived branches and `v*` tags. It uses
read-only repository access. The tag check compares the tag to the declared
package version. The image test starts a temporary viewer and checks health,
readiness, an empty catalog and the home page. It uses no host mounts.
CI does not create tags, publish releases or deploy infrastructure.
After the first green run, the owner can require the `checks` status
on all three long-lived branches. Keep the owner able to merge reviewed PRs.

## Publish a release image

The [image workflow](../.github/workflows/deploy.yml) is off by default.
It publishes a Docker image only. It cannot create a release, apply Terraform,
update Cloud Run or start collection. Continue using the release checklist above.

### Owner setup before activation

1. Complete [bootstrap and repository setup](../infra/README.md) with
   federation disabled. Protect `main` and restrict creation, movement and
   deletion of `v*` tags to the owner. Review workflow changes before merging.
2. Create the GitHub [production environment](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)
   named `production`. Allow only release tags matching `v*`, disable
   administrator bypass and require the owner (`Yerk0v`) as the only reviewer.
   For a one-person project the owner needs to be able to approve their
   own release. Keep the workflow off if these protections are unavailable.
3. Set these GitHub Actions **environment variables** on `production` from
   the Terraform outputs. No JSON keys or saved access tokens are needed.

   | Variable | Value |
   | --- | --- |
   | `GCP_WIF_PROVIDER` | Bootstrap output `github_provider` |
   | `GCP_DEPLOYER` | Bootstrap output `service_accounts.deployer` (email) |
   | `SUSCINE_IMAGE` | Production output `image`, without a tag or digest |

4. Review and apply the bootstrap switch `enable_github_deployments=true`.
   Keep passing `-var=enable_github_deployments=true` on later bootstrap
   plans while publishing is enabled. The default disables federation.
   Set the **repository variable** `SUSCINE_PUBLISH_IMAGES` to `true` last.
   The verification job reads this switch before entering the environment.
   Leave it unset during development.

### What happens on publication

A [published release](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#release)
triggers verification. Drafts and prereleases do not publish images. The
read-only job checks the numeric version, annotated tag, exact commit,
first-parent history of `main`, successful tag CI and the required reviewer.
If a check fails, resolve it before rerunning. Review the commit and workflow
before approving the pending production job.

Only that approved job can request a GitHub OIDC token. It exchanges it
through [Google authentication](https://github.com/google-github-actions/auth)
and uses a short-lived [Docker access token](https://docs.cloud.google.com/artifact-registry/docs/docker/authentication).
A new image must pass offline worker and viewer tests before push. The job
then pulls by digest, checks the commit label, repeats the smoke tests and
records the full digest reference in the job summary and `image` output.

On retry, an existing tag skips the build and push. A mismatched commit
label or failed smoke test stops the job. Investigate and cut a new release
if needed. Never move an existing tag. To pause future publications, unset
the repository switch and cancel any pending runs. Disable federation
through bootstrap to revoke future impersonation.

## Production settings

The [manual settings workflow](../infra/README.md#enable-the-settings-workflow)
has its own opt-in WIF identity. Publishing a release does not change
runtime settings. Use a reviewed tag containing the configuration workflow
when changing production variables.

## Proposed milestones

| Version | Scope |
| --- | --- |
| 0.1.0 | Local two-chain MVP and CI |
| 0.2.0 | Synthetic benchmarks, catalog caching and storage contracts |
| 0.3.0 | Firestore adapter and emulator parity |
| 0.4.0 | Firestore runtime, Terraform and approved image publishing |
| 0.5.0 | First controlled cloud trial |
| 0.6.0 | Cloud viewer and opt-in public HTTPS access |
| 0.7.0 | Configurable worker and reviewed production settings |
| Next | Operational monitoring and recovery drills |
| 1.0.0 | Stable public contract after release candidate validation |

These milestones guide planning. Choose each version from the actual
changes accepted for that release.
