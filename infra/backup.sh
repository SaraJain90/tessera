#!/usr/bin/env bash
# Nightly database dump, keeping the last 7. Run from cron, see docs/deploy.md.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p "$HOME/backups"
docker compose -f docker-compose.prod.yml --env-file deploy.env exec -T postgres \
  pg_dump -U tessera -Fc tessera > "$HOME/backups/tessera-$(date +%F).dump"
find "$HOME/backups" -name 'tessera-*.dump' -mtime +7 -delete
