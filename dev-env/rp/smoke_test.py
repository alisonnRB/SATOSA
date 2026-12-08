"""Drive the full authorization code flow: RP -> SATOSA -> Keycloak and back."""
import html
import os
import re
import sys
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse

import requests

PROXY_ISSUER = os.environ["PROXY_ISSUER"]
RPS = {"rp1": "http://localhost:5001", "rp2": "http://localhost:5002"}
# tenant -> (username == password, expected e-mail)
TENANTS = {
    "tenant-a": ("alice", "alice@tenant-a.example"),
    "tenant-b": ("bob", "bob@tenant-b.example"),
}


def submit_login_form(session, page, username, **kwargs):
    form = re.search(r'<form[^>]+id="kc-form-login"[^>]*?action="([^"]+)"', page.text, re.S)
    assert form, f"no Keycloak login form: {page.status_code} {page.url}\n{page.text[:500]}"
    data = {"username": username, "password": username}
    return session.post(html.unescape(form.group(1)), data=data, timeout=30, **kwargs)


def login(rp_name, tenant):
    rp_url, (username, email) = RPS[rp_name], TENANTS[tenant]
    s = requests.Session()
    page = s.get(f"{rp_url}/login/{tenant}", timeout=30)
    result = submit_login_form(s, page, username)
    assert result.url.startswith(rp_url), f"flow did not return to the RP: {result.status_code} {result.url}"

    claims = s.get(f"{rp_url}/me", timeout=30).json()
    assert claims and claims.get("email") == email, f"unexpected claims: {claims}"
    assert claims["iss"] == f"{PROXY_ISSUER}/{tenant}", f"unexpected issuer: {claims['iss']}"


def code_isolation():
    """A code issued by tenant-a must be useless at tenant-b."""
    redirect_uri = f"{RPS['rp1']}/callback/tenant-a"
    query = urlencode({
        "client_id": "rp1", "redirect_uri": redirect_uri, "response_type": "code",
        "scope": "openid", "state": "s", "nonce": "n",
    })
    s = requests.Session()
    page = s.get(f"{PROXY_ISSUER}/tenant-a/authorization?{query}", timeout=30)
    response = submit_login_form(s, page, "alice", allow_redirects=False)
    # Follow the redirects by hand, stopping before the RP consumes the code.
    while not response.headers["Location"].startswith(redirect_uri):
        response = s.get(urljoin(response.url, response.headers["Location"]), allow_redirects=False, timeout=30)
    code = dict(parse_qsl(urlparse(response.headers["Location"]).query))["code"]

    def exchange(tenant):
        data = {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri}
        return requests.post(f"{PROXY_ISSUER}/{tenant}/token", data=data, auth=("rp1", "rp1-secret"), timeout=30)

    wrong = exchange("tenant-b")
    assert wrong.status_code == 400, f"tenant-b accepted the code: {wrong.status_code} {wrong.text}"
    right = exchange("tenant-a")
    assert right.status_code == 200, f"tenant-a rejected its own code: {right.status_code} {right.text}"


def unknown_tenant():
    response = requests.get(f"{PROXY_ISSUER}/nope/.well-known/openid-configuration", timeout=30)
    assert response.status_code == 404, f"expected 404, got {response.status_code}"


def main():
    checks = [(f"{rp} / {tenant}", lambda rp=rp, tenant=tenant: login(rp, tenant)) for rp in RPS for tenant in TENANTS]
    checks += [("code of tenant-a rejected by tenant-b", code_isolation), ("unknown tenant is 404", unknown_tenant)]

    failures = 0
    for label, check in checks:
        try:
            check()
            print(f"PASS  {label}")
        except Exception as error:
            failures += 1
            print(f"FAIL  {label}: {error!r}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
