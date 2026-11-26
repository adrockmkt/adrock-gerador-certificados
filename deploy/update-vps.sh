#!/usr/bin/env bash
# Update only this installation to an already-fetched commit, after staged tests.
set -euo pipefail
umask 077
app_dir=/home/adrock/apps/gerador-certificados
env_file=/etc/adrock/gerador-certificados.env
test "$(id -u)" -eq 0
revision=${1:?Informe o commit completo previamente testado}
[[ "$revision" =~ ^[0-9a-f]{40}$ ]]
test -z "$(git -C "$app_dir" status --porcelain)"
git -C "$app_dir" cat-file -e "${revision}^{commit}"
previous=$(git -C "$app_dir" rev-parse HEAD)
if systemctl is-active --quiet gerador-certificados-email.service || systemctl is-active --quiet gerador-certificados-email.timer; then
    echo "Worker ativo detectado. Pare o worker/timer antes desta atualização." >&2
    exit 1
fi
# The old installation already has an operational backup command.
bash "$app_dir/deploy/backup-vps.sh"
systemctl stop gerador-certificados.service
rollback() {
    git -C "$app_dir" checkout --detach "$previous"
    systemctl start gerador-certificados.service
}
trap rollback ERR
git -C "$app_dir" checkout --detach "$revision"
chmod -R a+rX "$app_dir/app" "$app_dir/deploy" "$app_dir/tests"
cd "$app_dir"
set -a
source "$env_file"
set +a
# This release remains simulated until separate SMTP configuration/homologation.
export EMAIL_TRANSPORT=simulated EMAIL_SEND_ENABLED=0
"$app_dir/.venv/bin/python" -m flask --app app upgrade-db
chown -R certgen:certgen /var/lib/gerador-certificados
systemctl start gerador-certificados.service
systemctl is-active --quiet gerador-certificados.service
status=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 \
  -H 'Host: mobiledelivery.com.br' -H 'X-Forwarded-Prefix: /gerador-certificados' \
  -H 'X-Forwarded-Proto: https' http://127.0.0.1:8012/login)
test "$status" = 200
trap - ERR
echo "Aplicação atualizada para $revision; serviço ativo e login HTTP 200."
