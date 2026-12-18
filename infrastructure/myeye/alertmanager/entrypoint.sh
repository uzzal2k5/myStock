#!/bin/sh
# Renders runtime secrets for Alertmanager (it cannot read environment variables itself).
#   MYEYE_WEBHOOK_TOKEN           bearer token myEye expects on its webhook (required)
#   MYEYE_FALLBACK_WEBHOOK_URL    optional webhook for MyEyeDown / Watchdog (dead-man's switch)
set -eu
mkdir -p /alertmanager/secrets
umask 077
printf '%s' "${MYEYE_WEBHOOK_TOKEN:?MYEYE_WEBHOOK_TOKEN is required}" > /alertmanager/secrets/webhook-token
if [ -n "${MYEYE_FALLBACK_WEBHOOK_URL:-}" ]; then
  printf '%s' "$MYEYE_FALLBACK_WEBHOOK_URL" > /alertmanager/secrets/fallback-url
  cp /etc/alertmanager/alertmanager.yml /alertmanager/alertmanager.yml
else
  # No fallback: keep the receivers but without integrations (alerts to them are dropped).
  grep -v '# fallback' /etc/alertmanager/alertmanager.yml > /alertmanager/alertmanager.yml
fi
exec /bin/alertmanager --config.file=/alertmanager/alertmanager.yml --storage.path=/alertmanager/data "$@"
