#!/usr/bin/env bash
# Runs only when a deployment was started and a later step failed: put the
# previously running image back (app service only) and wait until it is healthy.
source "$(dirname "$0")/common.sh"

previous="$(cat .deploy-previous-image 2>/dev/null || echo none)"
[ "$previous" != none ] || fail "no previous image recorded; nothing to roll back to"

step "ROLLBACK: restoring the previous image $(echo "$previous" | cut -c1-19)"
docker tag "$previous" "$DEPLOYED"
compose up --detach --no-deps --no-build app
wait_healthy app 240
echo "Rolled back. The failed build was NOT left running."
