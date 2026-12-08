#!/bin/sh
set -e
# The signing key is generated on first start and kept in a volume, never in git.
[ -f /var/lib/satosa/frontend.key ] || openssl genrsa -out /var/lib/satosa/frontend.key 2048
export PYTHONDONTWRITEBYTECODE=1
exec gunicorn -b 127.0.0.1:8000 --workers 2 --reload --access-logfile - \
    --certfile /certs/server.crt --keyfile /certs/server.key satosa.wsgi:app
