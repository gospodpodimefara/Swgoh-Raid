#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

[[ -f "$ROOT_DIR/.env" ]] || { echo "Missing .env; run ops/install.sh first." >&2; exit 1; }
[[ -f "$ROOT_DIR/compose.yaml" ]] || { echo "Missing compose.yaml." >&2; exit 1; }
[[ -d "$ROOT_DIR/data/security" ]] || { echo "Missing data/security; run ops/install.sh first." >&2; exit 1; }

# This script is stored on the VM in /srv/raidhub/ops. It is deliberately NOT
# copied from GitHub: GitHub contains the application source, not VM operations.
# The current app.py supports RAIDHUB_MAINTENANCE_FLAG_FILE and /maintenance-status.

# Confirm the persistent writable bind mount already present in compose.yaml.
grep -Fq './data/security:/data/security:rw' "$ROOT_DIR/compose.yaml" \
  || { echo "compose.yaml must include the existing ./data/security:/data/security:rw mount; refusing to update." >&2; exit 1; }

GITHUB_REPOSITORY="$(sed -n 's/^GITHUB_REPOSITORY=//p' "$ROOT_DIR/.env" | tail -n 1)"
TEMP_DIR="$(mktemp -d "$ROOT_DIR/.app-update.XXXXXX")"
BACKUP_DIR="$ROOT_DIR/.app-previous"
MAINTENANCE_FLAG="$ROOT_DIR/data/security/maintenance.enabled"
COMPOSE_OVERRIDE="$TEMP_DIR/maintenance-compose.override.yaml"

cat > "$COMPOSE_OVERRIDE" <<'YAML'
services:
  raid-hub:
    environment:
      RAIDHUB_MAINTENANCE_FLAG_FILE: /data/security/maintenance.enabled
      RAIDHUB_MAINTENANCE_MODE: ""
YAML

COMPOSE=(docker compose --env-file "$ROOT_DIR/.env" -f "$ROOT_DIR/compose.yaml" -f "$COMPOSE_OVERRIDE")
MAINTENANCE_WAS_ACTIVE=0
MAINTENANCE_ACTIVATED=0
BACKUP_CREATED=0
KEEP_MAINTENANCE=0

wait_healthy() {
  local attempt
  for attempt in $(seq 1 240); do
    if curl -fsS --max-time 5 http://127.0.0.1:8000/healthz >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  return 1
}

maintenance_status() {
  curl -fsS --max-time 5 "http://127.0.0.1:8000/maintenance-status?check=$(date +%s)" \
    | python3 -c 'import json,sys; print("1" if json.load(sys.stdin).get("maintenance") is True else "0")'
}

wait_for_maintenance_page() {
  local attempt page status
  for attempt in $(seq 1 30); do
    status="$(maintenance_status 2>/dev/null || true)"
    page="$(curl -fsS --max-time 5 http://127.0.0.1:8000/ 2>/dev/null || true)"
    if [[ "$status" == "1" && "$page" == *'data-i18n="maintenanceMode"'* ]]; then
      return 0
    fi
    sleep 1
  done
  return 1
}

wait_for_normal_site() {
  local attempt page status
  for attempt in $(seq 1 30); do
    status="$(maintenance_status 2>/dev/null || true)"
    page="$(curl -fsS --max-time 5 http://127.0.0.1:8000/ 2>/dev/null || true)"
    if [[ "$status" == "0" && -n "$page" && "$page" != *'data-i18n="maintenanceMode"'* ]]; then
      return 0
    fi
    sleep 1
  done
  return 1
}

rollback() {
  echo "Rolling back to the previous Raid Hub source..." >&2
  if [[ "$BACKUP_CREATED" -ne 1 || ! -d "$BACKUP_DIR" ]]; then
    echo "No saved previous application source is available for rollback." >&2
    return 1
  fi

  rm -rf "$ROOT_DIR/app"
  mv "$BACKUP_DIR" "$ROOT_DIR/app"
  BACKUP_CREATED=0

  "${COMPOSE[@]}" build raid-hub || return 1
  "${COMPOSE[@]}" up -d --no-deps raid-hub || return 1
  wait_healthy || { echo "Rollback container did not become healthy; maintenance remains enabled." >&2; return 1; }
  wait_for_maintenance_page || { echo "Rollback is healthy but maintenance was not confirmed; maintenance remains enabled." >&2; return 1; }
  echo "Previous version restored and healthy (maintenance still active)." >&2
}

remove_maintenance_flag_and_verify() {
  rm -f "$MAINTENANCE_FLAG"
  if wait_for_normal_site; then
    return 0
  fi
  # Do not leave visitors staring at a broken/uncertain page.
  install -m 0644 /dev/null "$MAINTENANCE_FLAG"
  return 1
}

cleanup() {
  local exit_code=$?
  trap - EXIT

  if [[ "$exit_code" -ne 0 && "$BACKUP_CREATED" -eq 1 ]]; then
    if ! rollback; then
      KEEP_MAINTENANCE=1
      echo "Automatic rollback failed. Maintenance flag has been left enabled for recovery." >&2
    fi
  fi

  if [[ "$MAINTENANCE_ACTIVATED" -eq 1 && "$MAINTENANCE_WAS_ACTIVE" -eq 0 && "$KEEP_MAINTENANCE" -eq 0 ]]; then
    if wait_healthy; then
      if remove_maintenance_flag_and_verify; then
        echo "Maintenance disabled; the healthy Raid Hub site is back online." >&2
      else
        KEEP_MAINTENANCE=1
        echo "Normal homepage could not be verified. Maintenance has been re-enabled." >&2
      fi
    else
      KEEP_MAINTENANCE=1
      echo "Site health could not be confirmed. Maintenance flag has been left enabled." >&2
    fi
  fi

  rm -rf "$TEMP_DIR"
  exit "$exit_code"
}
trap cleanup EXIT

# Refuse to overwrite an earlier recovery copy.
[[ ! -e "$BACKUP_DIR" ]] || { echo "A previous backup exists at $BACKUP_DIR; inspect it before updating." >&2; exit 1; }

wait_healthy || { echo "Current Raid Hub is not healthy; refusing to begin an update." >&2; exit 1; }
# Confirm the currently deployed integration can serve the page and status endpoint.
curl -fsS --max-time 5 http://127.0.0.1:8000/maintenance-status >/dev/null \
  || { echo "The deployed app lacks /maintenance-status. Update the maintenance app integration first; no update was started." >&2; exit 1; }
"${COMPOSE[@]}" exec -T raid-hub test -r /app/maintenance.html \
  || { echo "The running container cannot read /app/maintenance.html; refusing to update." >&2; exit 1; }

CURRENT_STATUS="$(maintenance_status)" \
  || { echo "Could not read the current maintenance status; refusing to update." >&2; exit 1; }
if [[ "$CURRENT_STATUS" == "1" ]]; then
  MAINTENANCE_WAS_ACTIVE=1
fi

# The host-mounted flag survives container replacement. The Compose override
# points the existing app at it for every container created during this update.
install -m 0644 /dev/null "$MAINTENANCE_FLAG"
MAINTENANCE_ACTIVATED=1
"${COMPOSE[@]}" up -d --no-deps raid-hub
wait_healthy || { echo "Application did not become healthy after enabling maintenance." >&2; exit 1; }
wait_for_maintenance_page || { echo "Maintenance page did not appear; refusing to update." >&2; exit 1; }
echo "Maintenance page is active. Starting Raid Hub update..."

if [[ -n "$GITHUB_REPOSITORY" ]]; then
  python3 - "$GITHUB_REPOSITORY" <<'PYURL'
import re, sys
value = sys.argv[1]
pattern = r"(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?"
if not re.fullmatch(pattern, value):
    raise SystemExit("GITHUB_REPOSITORY must be a plain github.com owner/repository URL without credentials, query strings or extra paths.")
PYURL
  command -v git >/dev/null 2>&1 || { echo "git is required to fetch GitHub updates." >&2; exit 1; }

  echo "Fetching application source from GitHub..."
  git clone --depth 1 --no-tags -- "$GITHUB_REPOSITORY" "$TEMP_DIR/source"

  for required in app.py index.html requirements.txt Dockerfile entrypoint.sh maintenance.html; do
    [[ -s "$TEMP_DIR/source/$required" ]] || { echo "GitHub repository is missing $required; refusing update." >&2; exit 1; }
  done
  grep -q 'maintenance\.html' "$TEMP_DIR/source/Dockerfile" \
    || { echo "Dockerfile does not copy maintenance.html into the image; refusing update." >&2; exit 1; }
  grep -q 'RAIDHUB_MAINTENANCE_FLAG_FILE' "$TEMP_DIR/source/app.py" \
    || { echo "GitHub app.py does not support the persistent maintenance flag path; refusing update." >&2; exit 1; }
  grep -q 'maintenance-status' "$TEMP_DIR/source/app.py" \
    || { echo "GitHub app.py does not provide /maintenance-status; refusing update." >&2; exit 1; }

  mv "$ROOT_DIR/app" "$BACKUP_DIR"
  BACKUP_CREATED=1
  mv "$TEMP_DIR/source" "$ROOT_DIR/app"

  "${COMPOSE[@]}" build raid-hub
  "${COMPOSE[@]}" up -d --no-deps raid-hub
  wait_healthy || { echo "Updated application did not become healthy." >&2; exit 1; }
else
  echo "GITHUB_REPOSITORY is empty. Rebuilding the application bundled in this package."
  "${COMPOSE[@]}" build raid-hub
  "${COMPOSE[@]}" up -d --no-deps raid-hub
  wait_healthy || { echo "Raid Hub did not become healthy; inspect its logs." >&2; exit 1; }
fi

wait_for_maintenance_page \
  || { echo "Updated container is healthy but maintenance mode was not retained; refusing to declare success." >&2; exit 1; }
echo "Updated container is healthy and still showing the maintenance page."

if [[ "$MAINTENANCE_WAS_ACTIVE" -eq 0 ]]; then
  remove_maintenance_flag_and_verify \
    || { echo "Normal homepage could not be verified after update; triggering rollback." >&2; exit 1; }
  MAINTENANCE_ACTIVATED=0
  echo "Update successful. Maintenance disabled; Raid Hub is back online."
else
  echo "Update successful. Maintenance was already active before this update, so it remains enabled."
fi

rm -rf "$BACKUP_DIR"
BACKUP_CREATED=0
"${COMPOSE[@]}" ps
