"""Drive the full authorization code flow: RP -> SATOSA -> Keycloak and back."""
import html
import re
import sys

import requests

RPS = {"rp1": "http://localhost:5001", "rp2": "http://localhost:5002"}
# idp_hint -> (username == password, expected e-mail)
CASES = {
    "tenant-a": ("alice", "alice@tenant-a.example"),
    "tenant-b": ("bob", "bob@tenant-b.example"),
}


def login(rp_url, hint, username):
    s = requests.Session()

    page = s.get(f"{rp_url}/login", params={"idp_hint": hint}, timeout=30)
    form = re.search(r'<form[^>]+id="kc-form-login"[^>]*?action="([^"]+)"', page.text, re.S)
    if not form:
        raise AssertionError(f"no Keycloak login form: {page.status_code} {page.url}\n{page.text[:500]}")

    result = s.post(html.unescape(form.group(1)), data={"username": username, "password": username}, timeout=30)
    if not result.url.startswith(rp_url):
        raise AssertionError(f"flow did not return to the RP: {result.status_code} {result.url}\n{result.text[:500]}")
    return s.get(f"{rp_url}/me", timeout=30).json()


def main():
    failures = 0
    for rp_name, rp_url in RPS.items():
        for hint, (username, email) in CASES.items():
            label = f"{rp_name} / {hint}"
            try:
                claims = login(rp_url, hint, username)
                assert claims and claims.get("email") == email, f"unexpected claims: {claims}"
                print(f"PASS  {label}: {claims['email']}")
            except Exception as error:
                failures += 1
                print(f"FAIL  {label}: {error}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
