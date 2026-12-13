#!/usr/bin/env bash
set -euo pipefail

# A push that already sets a new version (including the first release) uses it as-is.
if [[ "$BEFORE" != 0000000000000000000000000000000000000000 ]]; then
  old_version=$(git show "$BEFORE:pyproject.toml" |
    python3 -c 'import sys, tomllib; print(tomllib.load(sys.stdin.buffer)["project"]["version"])')
  pushed_version=$(uv version --short)
  if [[ "$pushed_version" != "$old_version" ]]; then
    printf 'revision=%s\n' "$GITHUB_SHA" >> "$GITHUB_OUTPUT"
    exit 0
  fi
fi
trailer="Version-Bump-For: $GITHUB_SHA"

for attempt in {1..5}; do
  git fetch --no-tags origin main
  base=$(git rev-parse FETCH_HEAD)
  # A rerun should reuse the commit assigned to this push.
  previous=$(git log "$base" --first-parent -1 --format=%H --grep="^$trailer$")
  if [[ -n "$previous" ]]; then
    printf 'revision=%s\n' "$previous" >> "$GITHUB_OUTPUT"
    exit 0
  fi

  git switch --detach "$base"
  current=$(uv version --short)
  bump="patch"
  if (( ${current##*.} >= 9 )); then
    bump=minor
  fi
  uv version --bump "$bump" --no-sync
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

echo "Main kept advancing. Rerun this job to bump the version for $GITHUB_SHA." >&2
exit 1
