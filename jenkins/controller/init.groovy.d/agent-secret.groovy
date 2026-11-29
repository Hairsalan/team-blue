// =============================================================
// Hands the connection secret of the "blueportal-docker" agent to the agent
// container through a shared Docker volume (read-only on the agent side).
//
// The secret is Jenkins' own HMAC of the agent name (the same value Jenkins
// shows an administrator on the agent's page); it is derived from this
// controller's secret key and changes only if JENKINS_HOME is recreated.
// Runs at every controller start; never logged.
// =============================================================
import java.nio.file.Files
import java.nio.file.Paths
import java.nio.file.StandardCopyOption
import java.nio.file.attribute.PosixFilePermissions

def agentName = 'blueportal-docker'
def dir = Paths.get('/var/lib/jenkins-agent-secret')
def target = dir.resolve(agentName)
def temp = Files.createTempFile(dir, '.secret', '.tmp')
Files.setPosixFilePermissions(temp, PosixFilePermissions.fromString('rw-r-----'))
Files.write(temp, jenkins.slaves.JnlpAgentReceiver.SLAVE_SECRET.mac(agentName).getBytes('US-ASCII'))
Files.move(temp, target, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE)
println "[blueportal] Connection secret for agent '${agentName}' written to the shared agent volume."
