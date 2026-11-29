# =============================================================
# BluePortal Jenkins controller (Phase 6)
# =============================================================
# Jenkins LTS on JDK 21, configured entirely as code (JCasC, casc/*.yaml):
# no setup wizard, no clicking. The controller runs NO builds itself
# (0 executors) and has NO access to Docker; builds run on the separate
# "blueportal-docker" agent (jenkins/agent).
FROM jenkins/jenkins:2.580.3-lts-jdk21

# Plugins with exact versions. jenkins-plugin-cli refuses any plugin (or
# dependency) that needs a newer Jenkins core, so a successful build proves
# compatibility with this LTS release.
COPY --chown=jenkins:jenkins plugins.txt /usr/share/jenkins/ref/plugins.txt
RUN jenkins-plugin-cli --plugin-file /usr/share/jenkins/ref/plugins.txt --view-security-warnings

# Configuration as code (security realm, permissions, agent, pipeline job).
COPY casc/ /usr/share/jenkins/casc/
# ".override": re-copied into JENKINS_HOME on every start.
COPY init.groovy.d/agent-secret.groovy /usr/share/jenkins/ref/init.groovy.d/agent-secret.groovy.override

USER root
# Hand-over point for the agent's connection secret (a Docker volume shared
# read-only with the agent container; a new volume inherits this owner/mode).
RUN mkdir -p /var/lib/jenkins-agent-secret \
 && chown jenkins:jenkins /var/lib/jenkins-agent-secret \
 && chmod 750 /var/lib/jenkins-agent-secret
COPY --chmod=755 start-jenkins.sh /usr/local/bin/start-jenkins.sh
USER jenkins

ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/start-jenkins.sh"]
