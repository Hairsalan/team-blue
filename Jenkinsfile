// =============================================================
// BluePortal CI/CD pipeline (Phase 6)
// =============================================================
// Job "blueportal-pipeline" (defined in jenkins/controller/casc/jenkins.yaml)
// loads this file from GitHub, branch main. Triggered by SCM polling (every
// ~2 minutes) or manually with "Build Now".
//
//   Checkout -> Validation -> Automated tests -> Build -> Deploy -> Health check
//
// Every stage must pass before the next one starts: failed tests can never
// lead to a deployment. If the deployment or the health check fails, the
// previous image is restored automatically.
//
// Runs only on the "blueportal-docker" agent (the controller has no Docker
// access). The stage logic lives in scripts/ci/*.sh so it can be read and
// reviewed like any other code. No credentials appear in this file: the
// deployment configuration comes from the agent's read-only /run/secrets.
// =============================================================
pipeline {
    agent { label 'blueportal-docker' }

    options {
        skipDefaultCheckout(true)      // the Checkout stage does it explicitly
        disableConcurrentBuilds()      // one deployment at a time
        timeout(time: 30, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '30'))
    }

    environment {
        BLUEPORTAL_ENV_FILE = '/run/secrets/blueportal_env'
    }

    stages {
        stage('Checkout') {
            steps {
                script {
                    def scmVars = checkout scm
                    env.GIT_COMMIT = scmVars.GIT_COMMIT
                    env.GIT_BRANCH = scmVars.GIT_BRANCH
                    env.BUILD_LABEL = "Jenkins #${env.BUILD_NUMBER} (${scmVars.GIT_COMMIT.substring(0, 12)})"
                    currentBuild.description = "${scmVars.GIT_BRANCH} @ ${scmVars.GIT_COMMIT.substring(0, 12)}"
                }
                sh 'git log -1 --format="Commit:  %H%nAuthor:  %an%nDate:    %cd%nMessage: %s"'
            }
        }

        stage('Validation') {
            steps {
                sh 'bash scripts/ci/validate.sh'
            }
        }

        stage('Automated tests') {
            steps {
                sh 'bash scripts/ci/test.sh'
            }
            post {
                always {
                    junit testResults: 'test-results/*.xml', allowEmptyResults: true
                }
            }
        }

        stage('Build') {
            steps {
                sh 'bash scripts/ci/build.sh'
            }
        }

        stage('Deploy') {
            // Only the main branch is ever deployed.
            when { expression { env.GIT_BRANCH == 'origin/main' } }
            steps {
                script { env.DEPLOY_STARTED = 'true' }
                sh 'bash scripts/ci/deploy.sh'
            }
        }

        stage('Health check') {
            when { expression { env.DEPLOY_STARTED == 'true' } }
            steps {
                sh 'bash scripts/ci/healthcheck.sh'
            }
        }
    }

    post {
        success {
            echo "SUCCESS: ${env.BUILD_LABEL} passed all tests and is deployed."
        }
        failure {
            script {
                if (env.DEPLOY_STARTED == 'true') {
                    sh 'bash scripts/ci/rollback.sh'
                } else {
                    echo 'FAILED before deployment: the running application was not changed.'
                }
            }
        }
        always {
            sh 'bash scripts/ci/cleanup.sh || true'
        }
    }
}
