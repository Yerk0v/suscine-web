# Branches and releases

The owner reviews and merges every PR. Use [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/)
for commit subjects and PR titles. Follow [AGENTS.md](../AGENTS.md) for
local checks, identity and repository safety.

## First release

The local MVP is the candidate for `v0.1.0`. Its version is already in
[pyproject.toml](../pyproject.toml). The bootstrap PR goes to `main`.
After the owner merges it, verify CI on the exact merge commit. Publish
the release from that commit and create `develop` at the same commit.
Until `develop` exists, use `main` for bootstrap PRs.

## Normal workflow

| Work | Branch from | PR target |
| --- | --- | --- |
| Feature, fix, CI or docs | `develop` | `develop` |
| Release preparation | `develop` | `main` from temporary `release/X.Y.Z` |
| Release candidate fixes | `release/X.Y.Z` | `release/X.Y.Z` |
| Urgent production fix | `main` | `main` from `hotfix/*` |
| Synchronize after release or hotfix | `main` | `develop` |

Use short-lived topic branches. Squashing an individual feature PR is fine.
Prefer merge commits for releases and synchronization to retain shared
history. If a release needs corrections, send small PRs to its release
branch. Keep unrelated work on `develop`.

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
2. Run the checks below. Review the PR and let the owner merge to `main`.
3. Verify the exact merged commit passed CI. Create an annotated tag on
   that commit. Verify the tag workflow passes, then publish the GitHub
   release using the reviewed notes. Publishing requires owner authorization.
4. Open a synchronization PR from `main` to `develop` after each release or
   hotfix. For the first release, initialize `develop` instead.
5. If a released fix is needed, ship a new patch. For future cloud
   deployments, restore the prior compatible image digest while preparing
   the fix. Review [operations](operations.md) before changing stored data.

## Reproduce CI

Use Python 3.12, uv, Google Chrome and Docker. Run from the repository root.

```bash
uv sync --locked --inexact
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run pytest -q tests/*chrome.py
docker compose -f compose.yaml config --quiet
docker compose -f compose.yaml -f compose.email.yaml config --quiet
docker build -t suscine:ci .
docker run --rm --init --network none suscine:ci worker --plan
docker run --rm --init --network none -i --entrypoint python suscine:ci - < tests/container_smoke.py
```

[CI](../.github/workflows/ci.yml) checks PRs to `main`, `develop` and
`release/**`, pushes to both long-lived branches and `v*` tags. It uses
read-only repository access. The tag check compares the tag to the declared
package version. The image test starts a temporary viewer and checks health,
readiness, an empty catalog and the home page. It uses no host mounts.
CI does not create tags, publish releases or deploy infrastructure.
After the first green run, the owner can require the `checks` status
on both long-lived branches. Keep the owner able to merge reviewed PRs.

## Proposed milestones

| Version | Scope |
| --- | --- |
| 0.1.0 | Local two-chain MVP and CI |
| 0.2.0 | Synthetic benchmarks, catalog caching and storage contracts |
| 0.3.0 | Firestore adapter and emulator parity |
| 0.4.0 | Terraform, Workload Identity Federation and approved deployments |
| 0.5.0 | First controlled cloud trial |
| 0.6.0 | Operational monitoring and recovery drills |
| 1.0.0 | Stable public contract after release candidate validation |

These milestones guide planning. Choose each version from the actual
changes accepted for that release.
