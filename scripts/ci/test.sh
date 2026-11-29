#!/usr/bin/env bash
# Stage "Automated tests": build the candidate image from this commit and run
# the complete test suite in it, through the existing "tests" service: the
# isolated test databases (test_blueportal, test_blueportal_employees) and the
# restricted blueportal_test MySQL user, which cannot read or write the real
# employees or blueportal databases. Writes a JUnit report for Jenkins.
source "$(dirname "$0")/common.sh"

step "Build the candidate image $CANDIDATE (commit ${GIT_COMMIT:0:12})"
docker build \
  --provenance=false --sbom=false \
  --build-context realm=keycloak/realm \
  --build-arg BLUEPORTAL_BUILD="$BUILD_LABEL" \
  --build-arg GIT_COMMIT="$GIT_COMMIT" \
  --tag "$CANDIDATE" \
  app
ok "candidate image $(docker image inspect --format '{{.Id}}' "$CANDIDATE" | cut -c1-19)"

step "Run the automated test suite in the candidate image"
name="blueportal-ci-tests-$BUILD_NUMBER"
docker rm --force "$name" >/dev/null 2>&1 || true
rm -rf test-results && mkdir -p test-results
set +e
BLUEPORTAL_TEST_IMAGE="$CANDIDATE" compose run --no-deps --no-TTY --name "$name" \
  --env BLUEPORTAL_JUNIT_XML=/tmp/blueportal-tests.xml tests
status=$?
set -e
docker cp "$name:/tmp/blueportal-tests.xml" test-results/blueportal-tests.xml >/dev/null 2>&1 \
  || echo "    (no JUnit report was produced)"
docker rm "$name" >/dev/null 2>&1 || true
[ "$status" -eq 0 ] || fail "automated tests failed (exit code $status): nothing is built or deployed"
ok "all tests passed"
