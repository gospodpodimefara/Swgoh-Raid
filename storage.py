"""
Neon (Postgres) storage for Raid Hub.

  * game_icons    - ability / status-effect PNGs (served at /raid/icons/<file>); your existing table
  * account_cache - saved player + raid lookups, one row per (kind, ally code, variant)

Enabled when the DATABASE_URL environment variable is set (the Neon connection string).
Without it, ENABLED is False and app.py falls back to the local disk cache, so the
project still runs on a PC exactly as before.

Every function is failure-tolerant: if Neon is unreachable the app keeps working and
simply fetches fresh data instead of crashing.
"""
import json
import os
import threading
import time
from functools import lru_cache

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
ENABLED = bool(DATABASE_URL)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

_lock = threading.Lock()
_ready = False
_icon_set = set()
_icon_set_loaded = False
_icon_set_failed_at = 0.0


def _connect():
    import psycopg
    return psycopg.connect(DATABASE_URL, connect_timeout=15)


def ensure():
    """Create the tables once. Returns True when the database is usable."""
    global _ready
    if not ENABLED:
        return False
    if _ready:
        return True
    with _lock:
        if _ready:
            return True
        with _connect() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS game_icons (
                       filename     text PRIMARY KEY,
                       content_type text,
                       content      bytea,
                       byte_size    bigint,
                       saved_at     bigint
                   )"""
            )
            conn.execute(
                """CREATE TABLE IF NOT EXISTS account_cache (
                       kind     text NOT NULL,
                       code     text NOT NULL,
                       variant  text NOT NULL DEFAULT '',
                       data     text NOT NULL,
                       saved_at timestamptz NOT NULL DEFAULT now(),
                       PRIMARY KEY (kind, code, variant)
                   )"""
            )
        _ready = True
    return True


# ---------------------------------------------------------------- icons
def _load_icon_set():
    global _icon_set, _icon_set_loaded, _icon_set_failed_at
    if _icon_set_loaded:
        return
    if time.time() - _icon_set_failed_at < 30:
        return
    try:
        ensure()
        with _connect() as conn:
            rows = conn.execute("SELECT filename FROM game_icons").fetchall()
        _icon_set = {r[0] for r in rows}
        _icon_set_loaded = True
    except Exception as ex:
        _icon_set_failed_at = time.time()
        print(f"[raid hub] Could not list icons in Neon: {ex}", flush=True)


def icon_exists(filename):
    """Cheap in-memory check (the filename list is loaded once, not per call)."""
    if not ENABLED:
        return False
    _load_icon_set()
    return filename in _icon_set


def _decode_png(raw):
    """Icons were imported as a serialised Node Buffer ({"type":"Buffer","data":[137,80,...]}).
    Accept that format as well as plain PNG bytes."""
    if raw is None:
        return None
    raw = bytes(raw)
    if raw.startswith(PNG_SIGNATURE):
        return raw
    try:
        obj = json.loads(raw.decode("utf-8"))
        if isinstance(obj, dict) and obj.get("type") == "Buffer":
            data = bytes(obj["data"])
            if data.startswith(PNG_SIGNATURE):
                return data
    except Exception:
        pass
    return None


@lru_cache(maxsize=1024)
def _icon_get_cached(filename):
    with _connect() as conn:
        row = conn.execute("SELECT content FROM game_icons WHERE filename = %s", (filename,)).fetchone()
    return _decode_png(row[0]) if row else None


def icon_get(filename):
    if not ENABLED:
        return None
    try:
        ensure()
        data = _icon_get_cached(filename)
        if data is None:
            _icon_get_cached.cache_clear()   # do not remember misses
        return data
    except Exception as ex:
        print(f"[raid hub] Could not read icon {filename}: {ex}", flush=True)
        return None


def icon_put(filename, data):
    """Store a newly downloaded icon as plain PNG bytes (same table, same columns)."""
    if not ENABLED:
        return False
    try:
        ensure()
        with _connect() as conn:
            conn.execute(
                "INSERT INTO game_icons (filename, content_type, content, byte_size, saved_at) "
                "VALUES (%s, 'image/png', %s, %s, %s) ON CONFLICT DO NOTHING",
                (filename, data, len(data), int(time.time())),
            )
        _icon_set.add(filename)
        return True
    except Exception as ex:
        print(f"[raid hub] Could not save icon {filename}: {ex}", flush=True)
        return False


# ---------------------------------------------------------------- saved profiles
def account_get(kind, code, variant=""):
    """Return the stored JSON text, or None."""
    if not ENABLED:
        return None
    try:
        ensure()
        with _connect() as conn:
            row = conn.execute(
                "SELECT data FROM account_cache WHERE kind = %s AND code = %s AND variant = %s",
                (kind, str(code), variant or ""),
            ).fetchone()
        return row[0] if row else None
    except Exception as ex:
        print(f"[raid hub] Could not read {kind} for {code} from Neon: {ex}", flush=True)
        return None


def account_put(kind, code, data_text, variant=""):
    if not ENABLED:
        return False
    try:
        ensure()
        with _connect() as conn:
            conn.execute(
                "INSERT INTO account_cache (kind, code, variant, data, saved_at) "
                "VALUES (%s, %s, %s, %s, now()) "
                "ON CONFLICT (kind, code, variant) DO UPDATE SET data = EXCLUDED.data, saved_at = now()",
                (kind, str(code), variant or "", data_text),
            )
        return True
    except Exception as ex:
        print(f"[raid hub] Could not save {kind} for {code} to Neon: {ex}", flush=True)
        return False
