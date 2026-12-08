# Ambiente de testes OIDC

SATOSA (código local de `../src`) entre duas aplicações OIDC e dois provedores,
usando as factories de frontend e backend OpenID Connect.

```
rp1 :5001 ─┐                      ┌─ Keycloak :8443  realm tenant-a  (alice/alice)
           ├─> SATOSA :8000 ──────┤
rp2 :5002 ─┘        │             └─ Keycloak :8443  realm tenant-b  (bob/bob)
                  Redis :6379
```

Requer Linux (os serviços usam a rede do host). Somente desenvolvimento:
CA e segredos descartáveis. SATOSA e Keycloak usam HTTPS porque o frontend e o
backend OIDC exigem issuer `https`.

```bash
cd dev-env
docker compose up -d --build --wait   # sobe tudo
docker compose run --rm smoke         # testa o fluxo completo
docker compose logs -f satosa
docker compose down                   # remove os containers (mantém CA e chave)
```

No navegador: <http://localhost:5001> e <http://localhost:5002>.
Console do Keycloak: <https://localhost:8443> (admin/admin).

O navegador vai alertar sobre o certificado em `:8000` e `:8443`: aceite a
exceção nos dois, ou importe a CA (`docker compose cp satosa:/certs/ca.crt .`).

## Tenants

O tenant vem do caminho, `<módulo>/<tenant>/<endpoint>`.

| O quê | URL |
|---|---|
| issuer visto pelos RPs | `https://localhost:8000/OIDC/<tenant>` |
| redirect_uri a registrar no provedor | `https://localhost:8000/upstream/<tenant>/callback` |

A origem dos tenants é escolhida em `tenant_store`, nos dois YAMLs de plugin.
Aqui é o `DirectoryTenantStore`: um arquivo por tenant em `satosa/conf/tenants/`,
com as seções `frontend` e `backend`. Criar, alterar ou apagar um arquivo vale
sem reiniciar, em até `cache_expiration_seconds` (10 aqui).

Mudanças em `../src` ou no restante da configuração: `docker compose restart satosa`.
Keycloak só reimporta realms em um container novo (`docker compose down`).
