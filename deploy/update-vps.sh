#!/usr/bin/env bash
# Update only this installation to an already-fetched commit, after staged tests.
set -euo pipefail
umask 077
app_dir=${CERTGEN_APP_DIR:-/home/adrock/apps/gerador-certificados}
env_file=${CERTGEN_ENV_FILE:-/etc/adrock/gerador-certificados.env}
data_dir=${CERTGEN_DATA_DIR:-/var/lib/gerador-certificados}
script_dir=$(cd -- "$(dirname -- "$0")" && pwd)
readiness_script=$(cat "$script_dir/wait-vps.sh")
test "$(id -u)" -eq 0
revision=${1:?Informe o commit completo previamente testado}
[[ "$revision" =~ ^[0-9a-f]{40}$ ]]
test -z "$(git -C "$app_dir" status --porcelain)"
git -C "$app_dir" cat-file -e "${revision}^{commit}"
previous=$(git -C "$app_dir" rev-parse HEAD)
if systemctl is-active --quiet gerador-certificados-email.service || systemctl is-active --quiet gerador-certificados-email.timer \
    || [ "$(systemctl show gerador-certificados-email.service -p ActiveState --value 2>/dev/null)" = activating ]; then
    echo "Worker ativo detectado. Pare o worker/timer antes desta atualização." >&2
    exit 1
fi
# The old installation already has an operational backup command.
bash "$app_dir/deploy/backup-vps.sh"
systemctl stop gerador-certificados.service
rollback() {
    trap - ERR
    git -C "$app_dir" checkout --detach "$previous"
    chmod -R a+rX "$app_dir/app" "$app_dir/deploy" "$app_dir/tests"
    systemctl start gerador-certificados.service
    bash -c "$readiness_script"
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
chown -R certgen:certgen "$data_dir"
runuser -u certgen -- "$app_dir/.venv/bin/python" -c 'from app import create_app; create_app(); print("service_user_boot_ok")'
systemctl start gerador-certificados.service
systemctl is-active --quiet gerador-certificados.service
bash -c "$readiness_script"
trap - ERR
echo "Aplicação atualizada para $revision; serviço ativo e login HTTP 200."
