"""
HTTPS smoke test of a deployed BluePortal, run on the Jenkins agent.

    python3 check_https.py <host> <ca-file>

Connects through Caddy exactly like a browser (the agent resolves the public
name to Caddy on the Docker network) and verifies the certificate chain and
host name against BluePortal's local CA. Standard library only.
"""

import http.client
import ssl
import sys
import time

HOST, CA_FILE = sys.argv[1], sys.argv[2]
TLS = ssl.create_default_context(cafile=CA_FILE)
TLS.minimum_version = ssl.TLSVersion.TLSv1_2
failures = 0


def request(path, tls=True):
    if tls:
        connection = http.client.HTTPSConnection(HOST, 443, context=TLS, timeout=15)
    else:
        connection = http.client.HTTPConnection(HOST, 80, timeout=15)
    connection.request("GET", path, headers={"User-Agent": "blueportal-jenkins-healthcheck"})
    response = connection.getresponse()
    response.read()
    connection.close()
    return response


def check(label, condition, detail=""):
    global failures
    print(f"    {'ok  ' if condition else 'FAIL'}  {label}" + (f"  ({detail})" if detail and not condition else ""))
    failures += 0 if condition else 1


# The app may need a moment after "healthy" until Caddy's upstream answers.
for attempt in range(12):
    try:
        health = request("/healthz/")
        if health.status == 200:
            break
    except OSError as error:
        health = error
    time.sleep(5)

check("https://%s/healthz/ answers 200 with a valid certificate" % HOST,
      getattr(health, "status", None) == 200, getattr(health, "status", health))
check("HSTS header is sent", "max-age=" in (getattr(health, "getheader", lambda *_: "")("Strict-Transport-Security") or ""))
home = request("/")
check("pages require sign-in (redirect to the SSO login)", home.status == 302, home.status)
plain = request("/", tls=False)
location = plain.getheader("Location") or ""
check("plain HTTP is redirected to HTTPS", plain.status in (301, 308) and location.startswith(f"https://{HOST}/"),
      f"{plain.status} {location}")

sys.exit(1 if failures else 0)
