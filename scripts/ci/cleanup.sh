#!/usr/bin/env bash
# Always runs at the end: remove this build's temporary tag and keep only the
# five most recent release tags (an image still in use is never deleted).
source "$(dirname "$0")/common.sh"

docker image rm "$CANDIDATE" >/dev/null 2>&1 || true
docker container rm --force "blueportal-ci-tests-$BUILD_NUMBER" >/dev/null 2>&1 || true
docker image ls "$APP_IMAGE" --format '{{.Tag}}' | grep -E '^build-[0-9]+$' | sort -t- -k2 -n | head -n -5 \
  | while read -r tag; do docker image rm "$APP_IMAGE:$tag" >/dev/null 2>&1 || true; done
echo "Kept release images: $(docker image ls "$APP_IMAGE" --format '{{.Tag}}' | grep -E '^build-' | sort -t- -k2 -n | tr '\n' ' ')"
