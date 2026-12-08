#!/bin/sh
set -eu

# Warm the local game-data/icon cache before Gunicorn starts serving requests.
# A missing external data source must not prevent the web process from starting.
python -c 'import app; app._prune_account_cache(force=True); print("[raid hub] Initial asset cache:", app.warm_game_icon_cache(), flush=True)' \
  || echo '[raid hub] Asset cache warm-up failed; it can retry when Strategy data is requested.' >&2

exec gunicorn \
  --bind 0.0.0.0:8000 \
  --workers 1 \
  --worker-class gthread \
  --threads 4 \
  --timeout 120 \
  --graceful-timeout 30 \
  --worker-tmp-dir /tmp \
  --access-logfile - \
  --error-logfile - \
  --capture-output \
  --preload \
  app:app
