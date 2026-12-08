#!/bin/sh
# Throwaway CA + localhost certificate, generated once into a volume.
set -e
cd /certs
[ -f server.crt ] && exit 0
openssl req -x509 -newkey rsa:2048 -nodes -days 825 -subj "/CN=SATOSA dev CA" \
    -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -keyout ca.key -out ca.crt
openssl req -newkey rsa:2048 -nodes -subj "/CN=localhost" -keyout server.key -out server.csr
printf 'subjectAltName=DNS:localhost,IP:127.0.0.1\nextendedKeyUsage=serverAuth\nbasicConstraints=CA:FALSE\nauthorityKeyIdentifier=keyid\n' > ext.cnf
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial -days 825 -extfile ext.cnf -out server.crt
rm -f server.csr ext.cnf ca.srl ca.key
# Keycloak runs as another user and must read the key (development only).
chmod 644 ca.crt server.crt server.key
