#!/usr/bin/env bash
set -euo pipefail
attempts=${CERTGEN_READY_ATTEMPTS:-30}
delay=${CERTGEN_READY_DELAY:-1}
for (( attempt=0; attempt<attempts; attempt++ )); do
    status=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 \
        -H 'Host: mobiledelivery.com.br' -H 'X-Forwarded-Prefix: /gerador-certificados' \
        -H 'X-Forwarded-Proto: https' http://127.0.0.1:8012/login || true)
    if [ "$status" = 200 ]; then exit 0; fi
    sleep "$delay"
done
echo 'O login não ficou pronto dentro do prazo.' >&2
exit 1
