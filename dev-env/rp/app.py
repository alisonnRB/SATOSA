"""Minimal OIDC Relying Party used to exercise the proxy."""
import os

from authlib.integrations.flask_client import OAuth
from flask import Flask, jsonify, redirect, render_template_string, request, session, url_for

NAME = os.environ["RP_NAME"]
PORT = int(os.environ["RP_PORT"])

app = Flask(__name__)
app.secret_key = f"dev-only-{NAME}"
# Cookies ignore ports: each app on localhost needs its own cookie name.
app.config["SESSION_COOKIE_NAME"] = f"{NAME}_session"

oauth = OAuth(app)
oauth.register(
    "proxy",
    client_id=os.environ["CLIENT_ID"],
    client_secret=os.environ["CLIENT_SECRET"],
    server_metadata_url=f"{os.environ['ISSUER']}/.well-known/openid-configuration",
    client_kwargs={"scope": "openid profile email"},
)

PAGE = """<!doctype html><title>{{ name }}</title><h1>{{ name }}</h1>
{% if user %}<pre>{{ user | tojson(indent=2) }}</pre><a href="/logout">Logout</a>
{% else %}<p><a href="/login?idp_hint=tenant-a">Login with tenant A</a> (alice/alice)</p>
<p><a href="/login?idp_hint=tenant-b">Login with tenant B</a> (bob/bob)</p>{% endif %}"""


@app.get("/")
def index():
    return render_template_string(PAGE, name=NAME, user=session.get("user"))


@app.get("/login")
def login():
    extra = {}
    if "idp_hint" in request.args:
        extra["idp_hint"] = request.args["idp_hint"]
    return oauth.proxy.authorize_redirect(url_for("callback", _external=True), **extra)


@app.get("/callback")
def callback():
    token = oauth.proxy.authorize_access_token()
    claims = dict(token["userinfo"])
    claims.update(oauth.proxy.userinfo(token=token))
    session["user"] = claims
    return redirect(url_for("index"))


@app.get("/me")
def me():
    return jsonify(session.get("user"))


@app.get("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    # Bound to loopback only; "localhost" keeps redirect_uri stable.
    app.run(host="127.0.0.1", port=PORT)
