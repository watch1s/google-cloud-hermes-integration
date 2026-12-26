#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
if ! id -u hermes-delivery >/dev/null 2>&1; then
  useradd --system --no-create-home --shell /usr/sbin/nologin hermes-delivery
fi
backup_dir="/var/backups/hermes-cloud-$(date -u +%Y%m%dT%H%M%SZ)"
if [ -f /opt/hermes-cloud/worker.py ] || [ -f /etc/systemd/system/hermes-cloud-delivery.service ]; then
  install -d -m 700 "$backup_dir"
  for f in /opt/hermes-cloud/worker.py /etc/systemd/system/hermes-cloud-gateway.service /etc/systemd/system/hermes-cloud-delivery.service; do
    if [ -f "$f" ]; then cp -a "$f" "$backup_dir/"; fi
  done
fi
install -d -m 700 /etc/hermes-cloud
install -d -o root -g hermes-delivery -m 750 /opt/hermes-cloud
for envfile in gateway.env delivery.env; do
  if [ -f "$envfile" ]; then
    install -m 600 "$envfile" /etc/hermes-cloud/
  elif [ ! -f "/etc/hermes-cloud/$envfile" ]; then
    echo "Missing required $envfile" >&2
    exit 1
  fi
done
install -o root -g hermes-delivery -m 640 worker.py /opt/hermes-cloud/
if [ -d /var/lib/hermes-delivery ]; then
  chown -R hermes-delivery:hermes-delivery /var/lib/hermes-delivery
fi
for name in gateway delivery; do
  if [ -f "$name.service" ]; then
    install -m 644 "$name.service" "/etc/systemd/system/hermes-cloud-$name.service"
  fi
done
systemctl daemon-reload
systemctl enable hermes-cloud-gateway hermes-cloud-delivery
systemctl restart hermes-cloud-gateway hermes-cloud-delivery
