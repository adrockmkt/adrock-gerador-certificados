#!/usr/bin/env bash
set -euo pipefail
umask 077

if [ "$(id -u)" -ne 0 ]; then
    echo "Execute como root." >&2
    exit 1
fi

archive_dir=${CERTGEN_ARCHIVE_DIR:-/var/backups/gerador-certificados}
data_dir=${CERTGEN_DATA_DIR:-/var/lib/gerador-certificados}
app_dir=${CERTGEN_APP_DIR:-/home/adrock/apps/gerador-certificados}
install -d -m 0700 -o root -g root "$archive_dir"
test -f "$data_dir/certificates.sqlite3"

active_units=()
active_count=0
restore_service() {
    for (( index=active_count-1; index>=0; index-- )); do
        systemctl start "${active_units[$index]}"
    done
}
trap restore_service EXIT
for service in gerador-certificados-email.timer gerador-certificados-email.service gerador-certificados.service; do
    if systemctl is-active --quiet "$service" || [ "$(systemctl show "$service" -p ActiveState --value 2>/dev/null)" = activating ]; then
        active_units+=("$service")
        active_count=$((active_count + 1))
        systemctl stop "$service"
    fi
done

"$app_dir/.venv/bin/python" \
    "$app_dir/app/backup.py" archive \
    --data-dir "$data_dir" --archive-dir "$archive_dir"
find "$archive_dir" -maxdepth 1 -type f -name 'backup-*.tar.gz' -mtime +14 -delete
