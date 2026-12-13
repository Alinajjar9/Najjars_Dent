#!/usr/bin/env bash
set -euo pipefail

tag="v$VERSION"
asset="NajjarDent.exe"
binary="dist/$asset"
title="Najjar Dent $tag"
revision=$(git rev-parse HEAD)

printf '%s  %s\n' "${ARTIFACT_DIGEST#sha256:}" "$binary" | sha256sum --check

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
  fi

  if [[ "$draft" == true ]]; then
    gh release edit "$tag" --draft=false --verify-tag
  fi
else
  gh release create "$tag" "$binary" --verify-tag --target "$revision" \
    --title "$title" \
    --notes "Download **$asset** under **Assets** and run it on Windows x64. The executable includes Python and Qt."
fi

printf '### [%s](%s/%s/releases/tag/%s)\n\nDownload **%s** under **Assets**.\n' \
  "$title" "$GITHUB_SERVER_URL" "$GITHUB_REPOSITORY" "$tag" "$asset" >> "$GITHUB_STEP_SUMMARY"
