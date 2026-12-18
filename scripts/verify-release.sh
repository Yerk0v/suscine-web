#!/usr/bin/env bash
set -euo pipefail

tag=${GITHUB_REF_NAME:?}
[[ $tag =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Expected a numeric version tag"; exit 1; }
version=$(python3 -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')
test "$tag" = "v$version"
test "$(git cat-file -t "refs/tags/$tag")" = tag
test "$(git rev-parse "refs/tags/$tag^{commit}")" = "$GITHUB_SHA"
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
git rev-list --first-parent origin/main | grep -Fx "$GITHUB_SHA" >/dev/null

result=$(gh run list --repo "$GITHUB_REPOSITORY" --workflow ci.yml --event push \
  --branch "$tag" --commit "$GITHUB_SHA" --limit 1 --json conclusion --jq '.[0].conclusion')
test "$result" = success || { echo "Tag CI must pass before publishing"; exit 1; }

reviewers=$(gh api "repos/$GITHUB_REPOSITORY/environments/production" \
  --jq '[.protection_rules[] | select(.type == "required_reviewers") | .reviewers[].reviewer.id]') \
  || { echo "Could not verify the production environment"; exit 1; }
# GitHub accepts any one required reviewer. Keep approval with the repository owner.
python3 -c 'import json, sys; sys.exit(json.loads(sys.argv[1]) != [71664180])' "$reviewers" \
  || { echo "Set the Suscine owner as the sole required production reviewer"; exit 1; }
