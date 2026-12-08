FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends xmlsec1 openssl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/satosa-src
COPY setup.py ./
COPY src ./src
# Editable install: compose mounts the local src/ over this copy.
RUN pip install --no-cache-dir -e '.[pyop_redis]'

COPY dev-env/satosa/entrypoint.sh dev-env/satosa/gen-certs.sh /
WORKDIR /etc/satosa
ENTRYPOINT ["sh", "/entrypoint.sh"]
