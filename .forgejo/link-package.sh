#!/usr/bin/env bash
# Link a package of the repository owner to this repository, so it is listed
# under the repository's packages (Forgejo stores packages per owner).
# Usage: link-package.sh <type> <name>   (env: REGISTRY_TOKEN)
# A failed link only warns: the package itself is already published.
set -euo pipefail

type="$1"
name="$2"
: "${REGISTRY_TOKEN:?REGISTRY_TOKEN is not set}"

owner="${GITHUB_REPOSITORY_OWNER,,}"
repo="${GITHUB_REPOSITORY#*/}"
url="${GITHUB_SERVER_URL%/}/api/v1/packages/$owner/$type/$name/-/link/$repo"

status=$(curl -sS -o /dev/null -w '%{http_code}' -X POST \
  --header "Authorization: Bearer $REGISTRY_TOKEN" "$url") || status=000
case "$status" in
  2??) echo "Linked $type package $name to $owner/$repo" ;;
  *) echo "::warning::Linking $type package $name to $owner/$repo failed: HTTP $status" ;;
esac
