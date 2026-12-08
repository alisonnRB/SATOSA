"""Minimal OIDC Relying Party used to exercise the proxy."""
import os

from authlib.integrations.flask_client import OAuth
from flask import Flask, abort, jsonify, redirect, render_template, request, session, url_for

NAME = os.environ["RP_NAME"]
PORT = int(os.environ["RP_PORT"])
# The issuer of a tenant is <PROXY_ISSUER>/<tenant>.
PROXY_ISSUER = os.environ["PROXY_ISSUER"]
# Only used to describe the flow on the page.
PROXY_BASE = PROXY_ISSUER.rsplit("/", 1)[0]
APP_TITLE = os.environ.get("RP_TITLE", NAME)
APP_COLOR = os.environ.get("RP_COLOR", "#1d4ed8")
# tenant -> label and test user (username == password)
TENANTS = {
    "tenant-a": {"label": "Tenant A", "user": "alice"},
    "tenant-b": {"label": "Tenant B", "user": "bob"},
}

app = Flask(__name__)
app.secret_key = f"dev-only-{NAME}"
# Cookies ignore ports: each app on localhost needs its own cookie name.
app.config["SESSION_COOKIE_NAME"] = f"{NAME}_session"

oauth = OAuth(app)
for tenant_id in TENANTS:
    oauth.register(
        tenant_id,
        client_id=os.environ["CLIENT_ID"],
        client_secret=os.environ["CLIENT_SECRET"],
        server_metadata_url=f"{PROXY_ISSUER}/{tenant_id}/.well-known/openid-configuration",
        client_kwargs={"scope": "openid profile email"},
    )

def client_for(tenant):
    if tenant not in TENANTS:
        abort(404)
    return oauth.create_client(tenant)


@app.get("/")
def index():
    return render_template(
        "index.html",
        name=NAME,
        title=APP_TITLE,
        color=APP_COLOR,
        client_id=os.environ["CLIENT_ID"],
        proxy_issuer=PROXY_ISSUER,
        proxy_base=PROXY_BASE,
        tenants=TENANTS,
        login=session.get("login"),
    )


@app.get("/login/<tenant>")
def login(tenant):
    response = client_for(tenant).authorize_redirect(url_for("callback", tenant=tenant, _external=True))
    session["authorization_url"] = response.headers["Location"]
    return response


@app.get("/callback/<tenant>")
def callback(tenant):
    client = client_for(tenant)
    token = client.authorize_access_token()
    # Kept to show each step on the page; the session is a signed cookie.
    session["login"] = {
        "tenant": tenant,
        "authorization_url": session.pop("authorization_url", None),
        "callback_path": request.path,
        "code": request.args["code"][:16] + "...",
        "id_token": dict(token["userinfo"]),
        "userinfo": dict(client.userinfo(token=token)),
    }
    return redirect(url_for("index"))


@app.get("/me")
def me():
    login = session.get("login")
    return jsonify({**login["id_token"], **login["userinfo"]} if login else None)


@app.get("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    # Bound to loopback only; "localhost" keeps redirect_uri stable.
    app.run(host="127.0.0.1", port=PORT)
