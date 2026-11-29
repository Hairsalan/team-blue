#!/bin/bash
# =============================================================
# BluePortal Jenkins agent start-up.
# Waits for the controller to publish this agent's connection secret in the
# shared (read-only) volume, then starts the official inbound agent, which
# connects to http://jenkins:8080 over WebSocket on the internal network.
# =============================================================
set -euo pipefail

SECRET_FILE="/var/lib/jenkins-agent-secret/${JENKINS_AGENT_NAME:?JENKINS_AGENT_NAME is not set}"
for _ in $(seq 1 60); do
  [ -s "$SECRET_FILE" ] && break
  echo "[blueportal-agent] waiting for the controller to publish the agent secret..."
  sleep 5
done
[ -s "$SECRET_FILE" ] || { echo "[blueportal-agent] ERROR: no agent secret at $SECRET_FILE" >&2; exit 1; }

# Docker access check (the socket must be mounted; see docker-compose.yml).
if ! docker version --format '[blueportal-agent] Docker engine {{.Server.Version}} reachable' 2>/dev/null; then
  echo "[blueportal-agent] WARNING: Docker engine not reachable; builds will fail." >&2
fi

JENKINS_SECRET="$(cat "$SECRET_FILE")"
export JENKINS_SECRET
exec /usr/local/bin/jenkins-agent "$@"
