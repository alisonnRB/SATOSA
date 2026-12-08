# OIDC test environment

SATOSA (the local code in `../src`) between two OIDC applications and two
providers, using the OpenID Connect frontend and backend factories.

```
rp1 :5001 ─┐                      ┌─ Keycloak :8443  realm tenant-a  (alice/alice)
           ├─> SATOSA :8000 ──────┤
rp2 :5002 ─┘        │             └─ Keycloak :8443  realm tenant-b  (bob/bob)
                  Redis :6379
```

Requires Linux (the services use the host network). Development only: the CA and
the secrets are throwaway. SATOSA and Keycloak use HTTPS because the OIDC
frontend and backend require an `https` issuer.

```bash
cd dev-env
docker compose up -d --build --wait   # start everything
docker compose run --rm smoke         # test the whole flow
docker compose logs -f satosa
docker compose down                   # remove the containers (keeps CA and key)
```

In the browser: <http://localhost:5001> and <http://localhost:5002>. Each
application has a page with the login buttons which, after the login, shows the
steps of the flow.
Keycloak console: <https://localhost:8443> (admin/admin).

The browser warns about the certificate on `:8000` and `:8443`: accept the
exception on both, or import the CA (`docker compose cp satosa:/certs/ca.crt .`).

## Tenants

The tenant comes from the path, `<module>/<tenant>/<endpoint>`.

| What | URL |
|---|---|
| issuer seen by the RPs | `https://localhost:8000/OIDC/<tenant>` |
| redirect_uri to register at the provider | `https://localhost:8000/upstream/<tenant>/callback` |

The source of the tenants is chosen by `tenant_store`, in both plugin YAMLs. Here
it is `DirectoryTenantStore`: one file per tenant in `satosa/conf/tenants/`, with
a `frontend` and a `backend` section. Creating, changing or deleting a file takes
effect without a restart, within `cache_expiration_seconds` (10 here).

Changes to `../src` or to the rest of the configuration:
`docker compose restart satosa`. Keycloak only imports the realms again in a new
container (`docker compose down`).

See [the documentation](../doc/README.md#multitenant-openid-connect-plugins-factories)
for the configuration of the factories.
