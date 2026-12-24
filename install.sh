#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
install -d -m 700 /etc/hermes-cloud /opt/hermes-cloud
install -m 600 gateway.env delivery.env /etc/hermes-cloud/
install -m 600 worker.py /opt/hermes-cloud/
for name in gateway delivery; do
  install -m 644 "$name.service" "/etc/systemd/system/hermes-cloud-$name.service"
done
systemctl daemon-reload
systemctl enable hermes-cloud-gateway hermes-cloud-delivery
systemctl restart hermes-cloud-gateway hermes-cloud-delivery
