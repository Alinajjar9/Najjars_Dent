#!/usr/bin/env bash
set -euo pipefail

pr_number=$1
if [[ ! "$pr_number" =~ ^[1-9][0-9]*$ ]]; then
  echo "Expected a pull request number." >&2
  exit 1
fi
trailer="Version-Bump-PR: $pr_number"

for attempt in {1..5}; do
  git fetch --no-tags origin main
  base=$(git rev-parse FETCH_HEAD)
  # A rerun should build the same version even if other PRs have merged since.
  previous=$(git log "$base" --first-parent -1 --format=%H --grep="^$trailer$")
  if [[ -n "$previous" ]]; then
    printf 'revision=%s\n' "$previous" >> "$GITHUB_OUTPUT"
    exit 0
  fi

  git switch --detach "$base"
  uv version --bump minor --no-sync
  version=$(uv version --short)
  git add -- pyproject.toml uv.lock
  git -c user.name='github-actions[bot]' \
      -c user.email='41898282+github-actions[bot]@users.noreply.github.com' \
      commit -m "Bump version to $version" -m "$trailer"

  if git push origin HEAD:refs/heads/main; then
    printf 'revision=%s\n' "$(git rev-parse HEAD)" >> "$GITHUB_OUTPUT"
    exit 0
  fi

  remote=$(git ls-remote --exit-code origin refs/heads/main)
  if [[ "${remote%%$'\t'*}" == "$base" ]]; then
    echo "GitHub rejected the version commit. Check the workflow's permission to push to main." >&2
    exit 1
  fi
  echo "Main advanced during attempt $attempt. Retrying from the latest commit."
done

echo "Main kept advancing. Rerun this job to bump the version for PR #$pr_number." >&2
exit 1
