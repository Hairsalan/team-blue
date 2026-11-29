#!/usr/bin/env bash
# Stage "Validation": project structure, syntax and configuration checks,
# and a healthy target environment. Fast, and nothing is built or changed.
source "$(dirname "$0")/common.sh"

step "Required files"
for file in Jenkinsfile docker-compose.yml .env.example .gitignore README.md \
            app/Dockerfile app/manage.py app/requirements.txt app/blueportal/settings.py \
            app/blueportal/settings_test.py app/docker/entrypoint.sh \
            caddy/Caddyfile keycloak/Dockerfile keycloak/realm/blueportal-realm.json \
            jenkins/controller/Dockerfile jenkins/controller/plugins.txt jenkins/agent/Dockerfile \
            scripts/db/setup-app-database.sh scripts/db/verify-employees.sh; do
  [ -f "$file" ] || fail "required file missing: $file"
done
ok "all required files present"

step "No secrets tracked by Git"
if git ls-files | grep -E '(^|/)\.env$|\.(pem|key|p12|pfx|crt)$|^certs/|^secrets/'; then
  fail "secret-like files are tracked by Git (see above)"
fi
ok "no .env, keys or certificates in the repository"

step "Docker Compose configuration"
compose config --quiet
compose --profile ci --profile test config --quiet
ok "docker-compose.yml is valid ($(compose --profile ci --profile test config --services | tr '\n' ' '))"

step "Python syntax (application and scripts)"
python3 - <<'PY'
import ast, pathlib, sys
files = [p for root in ("app", "scripts") for p in pathlib.Path(root).rglob("*.py")]
for path in files:
    try:
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError as error:
        sys.exit(f"Syntax error: {error}")
print(f"    ok  {len(files)} Python files parse")
PY

step "Keycloak realm definition"
python3 - <<'PY'
import json, re, sys
realm = json.load(open("keycloak/realm/blueportal-realm.json", encoding="utf-8"))
for client in realm["clients"]:
    if not re.fullmatch(r"\$\{[A-Z0-9_]+\}", client.get("secret", "")):
        sys.exit(f"client {client['clientId']}: secret must be a ${{...}} placeholder")
print(f"    ok  valid JSON, {len(realm['clients'])} clients, secrets are placeholders only")
PY

step "Shell scripts"
count=0
while IFS= read -r script; do bash -n "$script"; count=$((count + 1)); done < <(git ls-files '*.sh')
ok "$count shell scripts parse"

step "Caddyfile"
docker run --rm -i --network none caddy:2.11.9-alpine \
  sh -c 'cat > /tmp/Caddyfile && caddy validate --adapter caddyfile --config /tmp/Caddyfile >/dev/null 2>&1' < caddy/Caddyfile \
  || fail "caddy/Caddyfile is invalid"
ok "caddy/Caddyfile is valid"

step "Target environment"
for service in mysql keycloak caddy; do
  [ "$(health_of "$service")" = healthy ] || fail "$service is not healthy - start the stack: docker compose up -d"
  ok "$service is healthy"
done
# The Redis cache (Phase 8) is needed by the tests and the new app version.
# It holds only re-computable data, so starting it here is always safe.
ensure_redis
