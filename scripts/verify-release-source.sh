#!/usr/bin/env bash
set -euo pipefail
export GIT_NO_LAZY_FETCH=1

TAG="$1"
EXPECTED_COMMIT="$2"
EXPECTED_OBJECT="$3"
[[ "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+([.-]?[0-9A-Za-z]+)*$ ]]
[[ "$(git rev-parse HEAD)" == "$EXPECTED_COMMIT" ]]
[[ "$(git cat-file -t "refs/tags/$TAG")" == tag ]]
[[ "$(git rev-parse "refs/tags/$TAG")" == "$EXPECTED_OBJECT" ]]
[[ "$(git rev-parse "refs/tags/$TAG^{commit}")" == "$EXPECTED_COMMIT" ]]
REMOTE_OBJECT="$(git ls-remote --exit-code origin "refs/tags/$TAG" | cut -f1)"
[[ "$REMOTE_OBJECT" == "$EXPECTED_OBJECT" ]]
git -c maintenance.auto=false -c gc.auto=0 fetch --no-tags --no-prune \
  --no-write-fetch-head origin +refs/heads/main:refs/remotes/origin/main
git merge-base --is-ancestor "$EXPECTED_COMMIT" origin/main
echo "Verified $TAG ($EXPECTED_OBJECT) at $EXPECTED_COMMIT on main"
