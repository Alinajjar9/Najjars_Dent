#!/usr/bin/env bash
set -euo pipefail

tag="v$VERSION"
asset="NajjarDent.exe"
binary="dist/$asset"
title="Najjar Dent $tag"
revision=$(git rev-parse HEAD)

digest="${ARTIFACT_DIGEST#sha256:}"
printf '%s  %s\n' "$digest" "$binary" | sha256sum --check

# Only manage published Windows releases of this app. Compare version parts numerically.
releases=$(gh api --paginate "repos/$GITHUB_REPOSITORY/releases?per_page=100" |
  jq -s --arg asset "$asset" '
    add | map(select(
      (.draft or .prerelease | not) and
      (.tag_name | test("^v[0-9]+[.][0-9]+[.][0-9]+$")) and
      .name == ("Najjar Dent " + .tag_name) and
      any(.assets[]; .name == $asset)
    ) | {tag: .tag_name, version: (.tag_name[1:] | split(".") | map(tonumber))})')
parts=$(jq -cn --arg version "$VERSION" '$version | split(".") | map(tonumber)')
if jq -e --argjson version "$parts" 'any(.[]; .version > $version)' <<< "$releases" > /dev/null; then
  echo "A newer Windows release is already published. Skipping $tag." >> "$GITHUB_STEP_SUMMARY"
  exit 0
fi

# A normal tag push is repeatable and rejects a different commit for the same version.
git push origin "HEAD:refs/tags/$tag"

if release=$(gh release view "$tag" --json isDraft,assets,name,targetCommitish); then
  # A failed upload can leave the release in draft. Resume only our own draft.
  draft=$(jq -r '.isDraft' <<< "$release")
  if [[ "$draft" == true ]] && ! jq -e --arg title "$title" --arg revision "$revision" \
    '.name == $title and .targetCommitish == $revision' <<< "$release" > /dev/null; then
    echo "Another draft already uses $tag. Review it in GitHub Releases." >&2
    exit 1
  fi

  existing=$(jq -c --arg asset "$asset" '.assets[] | select(.name == $asset)' <<< "$release")
  if [[ -z "$existing" ]]; then
    gh release upload "$tag" "$binary"
  elif jq -e '.state == "starter" and .size == 0' <<< "$existing" > /dev/null; then
    # GitHub can leave an empty placeholder after an interrupted upload.
    gh release upload "$tag" "$binary" --clobber
  elif ! jq -e '.state == "uploaded" and .size > 0' <<< "$existing" > /dev/null; then
    echo "Check the incomplete asset $asset on release $tag before retrying." >&2
    exit 1
  else
    # A rebuild can differ byte-for-byte. Keep the intact asset for this same tagged commit.
    digest=$(jq -er '.digest | sub("^sha256:"; "")' <<< "$existing")
  fi

  if [[ "$draft" == true ]]; then
    gh release edit "$tag" --draft=false --verify-tag
  fi
else
  gh release create "$tag" "$binary" --verify-tag --target "$revision" \
    --title "$title" \
    --notes "Download **$asset** under **Assets** and run it on Windows x64. The executable includes Python and Qt."
fi

# Verify the published asset before retiring previous releases. Preserve the Git tags.
gh api "repos/$GITHUB_REPOSITORY/releases/tags/$tag" |
  jq -e --arg asset "$asset" --arg digest "sha256:$digest" '
    (.draft or .prerelease | not) and
    any(.assets[]; .name == $asset and .state == "uploaded" and .size > 0 and .digest == $digest)
  ' > /dev/null

older=$(jq -r --argjson version "$parts" '.[] | select(.version < $version) | .tag' <<< "$releases")
while read -r previous; do
  if [[ -n "$previous" ]]; then
    gh release delete "$previous" --yes
  fi
done <<< "$older"

printf '### [%s](%s/%s/releases/tag/%s)\n\nDownload **%s** under **Assets**.\n' \
  "$title" "$GITHUB_SERVER_URL" "$GITHUB_REPOSITORY" "$tag" "$asset" >> "$GITHUB_STEP_SUMMARY"
