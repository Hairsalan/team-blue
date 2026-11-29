# =============================================================
# BluePortal Jenkins build agent (Phase 6)
# =============================================================
# The ONLY place where pipeline steps run. Official inbound agent (JDK 21,
# connects to the controller over WebSocket) plus the Docker CLI with the
# Compose and Buildx plugins (static binaries from the official docker image)
# and Python 3 for validation and health checks.
#
# Security: this container talks to the Docker daemon through the mounted
# socket, which is equivalent to root on the Docker host. That is why it is a
# separate container: the Jenkins controller (web UI, credentials) has no
# Docker access at all, and only the blueportal-pipeline job may run here.
FROM docker:29.10.1-cli AS docker-cli

FROM jenkins/inbound-agent:3396.ve02b_5cde31b_2-5-jdk21
USER root
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=docker-cli /usr/local/libexec/docker/cli-plugins/docker-compose /usr/local/libexec/docker/cli-plugins/docker-compose
COPY --from=docker-cli /usr/local/libexec/docker/cli-plugins/docker-buildx /usr/local/libexec/docker/cli-plugins/docker-buildx
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 \
 && rm -rf /var/lib/apt/lists/* \
 && mkdir -p /var/lib/jenkins-agent-secret /home/jenkins/agent \
 && chown jenkins:jenkins /home/jenkins/agent
COPY --chmod=755 start-agent.sh /usr/local/bin/start-agent.sh
USER jenkins
ENTRYPOINT ["/usr/local/bin/start-agent.sh"]
