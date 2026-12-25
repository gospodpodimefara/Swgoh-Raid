"""
SWGOH Raid Hub server.

  python app.py   ->  http://localhost:8000

Serves the Raid Hub interface and its public API. The raw Comlink debug endpoint
is deliberately not exposed. Production runs under Gunicorn in a restricted
container; Comlink is reachable only over the private Docker network.
"""
import difflib
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import sqlite3
import shutil
import threading
import time
import uuid
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from flask import Flask, g, jsonify, make_response, request, send_from_directory

PROJECT_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("RAIDHUB_DATA_DIR", str(PROJECT_DIR / "data"))).resolve()
ASSETS_DIR = DATA_DIR / "assets"
RAID_ASSETS_DIR = ASSETS_DIR / "raid"
# Fleet Priority badges use the existing persistent image cache used by Raid Hub portraits.
# This is the known writable cache path; do not create a new /data/assets mount requirement.
FLEET_PRIORITY_GITHUB_BASE = (
    "https://raw.githubusercontent.com/"
    "gospodpodimefara/Swgoh-Raid/main/fleet-assets"
)
FLEET_PRIORITY_BADGE_MAX_BYTES = 2 * 1024 * 1024
LEAGUE_ASSETS_DIR = ASSETS_DIR / "leagues"
GAME_ICON_CACHE_DIR = DATA_DIR / "cache" / "icons"
FLEET_PRIORITY_ASSET_DIR = GAME_ICON_CACHE_DIR
GAME_ICON_CACHE_MANIFEST = DATA_DIR / "cache" / "game_icon_failures.json"
GAMEDATA_CACHE_DIR = DATA_DIR / "cache" / "gamedata"
ACCOUNT_DATA_CACHE_DIR = DATA_DIR / "accounts"
GUILD_MEMBER_CACHE_DIR = DATA_DIR / "cache" / "guild_rosters"
REFRESH_QUOTA_DB = DATA_DIR / "security" / "refresh_quota.sqlite3"

COMLINK = os.environ.get("COMLINK_URL", "http://comlink:3000").rstrip("/")
PORT = int(os.environ.get("PORT", "8000"))
APP_ENV = os.environ.get("APP_ENV", "production").lower()
if APP_ENV == "production":
    _comlink_url = urlparse(COMLINK)
    if (_comlink_url.scheme != "http" or _comlink_url.hostname != "comlink"
            or _comlink_url.port not in (None, 3000) or _comlink_url.username or _comlink_url.password):
        raise RuntimeError("Production Comlink must use the private Docker service at http://comlink:3000.")
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "1") not in ("0", "false", "False")
COOKIE_SIGNING_SECRET = os.environ.get("COOKIE_SIGNING_SECRET", "")
if APP_ENV == "production" and len(COOKIE_SIGNING_SECRET) < 32:
    raise RuntimeError("COOKIE_SIGNING_SECRET must contain at least 32 characters in production.")
if not COOKIE_SIGNING_SECRET:
    # Development-only fallback. Production containers refuse to start without a generated secret.
    COOKIE_SIGNING_SECRET = "development-only-change-me-before-public-use"
COOKIE_SIGNING_SECRET_BYTES = COOKIE_SIGNING_SECRET.encode("utf-8")

CACHE_SECONDS = 300          # player lookups are cached for 5 minutes to be kind to the game servers
MAX_MEMORY_CACHE_ENTRIES = 500
LOOKUP_SLOTS = threading.BoundedSemaphore(2)  # shared across the single Gunicorn worker
MAX_ACCOUNT_CACHE_DIRS = 400
MAX_ACCOUNT_CACHE_FILE_BYTES = 8 * 1024 * 1024
MAX_ACCOUNT_CACHE_TOTAL_BYTES = 1024 * 1024 * 1024
ACCOUNT_CACHE_TTL = 60 * 24 * 60 * 60
LANG_FILE = "Loc_ENG_US.txt"  # localization language used for titles
UA = {"User-Agent": "SWGOH-Raid-Hub/1.0 (+self-hosted guild planning tool)"}
LEAGUE_NAMES = ("CARBONITE", "BRONZIUM", "CHROMIUM", "AURODIUM", "KYBER")
REFRESH_CAPACITY = 5
AUTHORIZED_GUILD_CODES = ("197845449", "558159163")
GUILD_ROSTER_CACHE_TTL = 20 * 60
GUILD_TOKEN_TTL = 30 * 60

# Fleet Priority uses the reinforcement tags reconstructed from the APK and
# Comlink export. Display names are resolved from the game's English localization;
# lookup_names use the actual in-game ship names and never include capital ships.
FLEET_PRIORITY_SHIPS = [
    # Priority (decision-tree check 2)
    {"name": "Clone Sergeant's ARC-170", "lookup_names": ["Clone Sergeant's ARC-170"], "tag": "priority", "aliases": ["Clone Sergeant", "Clone Sergeant - Phase I"]},
    {"name": "Sun Fac's Geonosian Starfighter", "lookup_names": ["Sun Fac's Geonosian Starfighter"], "tag": "priority", "aliases": ["Sun Fac"]},
    {"name": "Outrider", "lookup_names": ["Outrider"], "tag": "priority", "aliases": ["Dash Rendar"]},
    {"name": "MG-100 StarFortress SF-17", "lookup_names": ["MG-100 StarFortress SF-17"], "tag": "priority", "aliases": ["Rose Tico", "Resistance Trooper"]},
    {"name": "Sith Fighter", "lookup_names": ["Sith Fighter"], "tag": "priority", "aliases": ["Sith Assassin"]},
    {"name": "Rogue One", "lookup_names": ["Rogue One"], "tag": "priority", "aliases": ["Bodhi Rook", "Pao"]},
    {"name": "Wedge Antilles's X-wing", "lookup_names": ["Wedge Antilles's X-wing", "Wedge's X-wing (Red 3)"], "tag": "priority", "aliases": ["Wedge Antilles", "Wedge"]},

    # Reinforce (decision-tree check 3)
    {"name": "Rebel B-wing", "lookup_names": ["Rebel B-wing", "B-wing Starfighter", "B-Wing Rebel"], "tag": "reinforce", "aliases": ["Captain Drogan", "Drogan", "B-Wing", "Bwing", "B Wing", "Rebel Bwing", "Rebel B Wing"]},
    {"name": "Comeuppance", "lookup_names": ["Comeuppance"], "tag": "reinforce", "aliases": ["Zorii Bliss"]},
    {"name": "Emperor's Shuttle", "lookup_names": ["Emperor's Shuttle"], "tag": "reinforce", "aliases": ["Emperor Palpatine", "Palpatine", "Royal Guard"]},
    {"name": "Hound's Tooth", "lookup_names": ["Hound's Tooth"], "tag": "reinforce", "aliases": ["Bossk"]},
    {"name": "Hyena Bomber", "lookup_names": ["Hyena Bomber"], "tag": "reinforce", "aliases": ["General Grievous"]},
    {"name": "Han's Millennium Falcon", "base_id": "MILLENNIUMFALCON", "lookup_names": ["Han's Millennium Falcon", "Millennium Falcon"], "tag": "reinforce", "aliases": ["Han Solo", "Chewbacca", "Chewie"]},
    {"name": "Phantom II", "lookup_names": ["Phantom II"], "tag": "reinforce", "aliases": ["Sabine Wren", "Ezra Bridger", "Chopper"]},
    {"name": "Razor Crest", "lookup_names": ["Razor Crest"], "tag": "reinforce", "aliases": ["The Mandalorian", "Mandalorian", "Din Djarin", "Beskar Mando"]},
    {"name": "B-28 Extinction-class Bomber", "lookup_names": ["B-28 Extinction-class Bomber", "Sith Bomber"], "tag": "reinforce", "aliases": ["Sith Marauder", "B-28", "B28"]},
    {"name": "Mark VI Interceptor", "lookup_names": ["Mark VI Interceptor", "Sith Supremacy-class Starfighter"], "tag": "reinforce", "aliases": ["Mark VI", "Sith Empire Trooper"]},
    {"name": "Slave I", "lookup_names": ["Slave I"], "tag": "reinforce", "aliases": ["Boba Fett"]},
    {"name": "TIE/IN Interceptor Prototype", "base_id": "TIEINTERCEPTOR", "lookup_names": ["TIE/IN Interceptor Prototype", "TIE Interceptor"], "tag": "reinforce", "aliases": ["Second Sister"]},
    {"name": "BTL-B Y-wing Starfighter", "lookup_names": ["BTL-B Y-wing Starfighter", "Clone Wars Y-wing"], "tag": "reinforce", "aliases": ["BTL-B Y-wing", "Y-wing Starfighter"]},
    {"name": "Rebel Y-wing", "lookup_names": ["Rebel Y-wing"], "tag": "reinforce", "aliases": ["Rebel Y Wing"]},

    # Conditional Team Heal / Team Heal Excluding Self (checks 6–9)
    {"name": "Plo Koon's Jedi Starfighter", "lookup_names": ["Plo Koon's Jedi Starfighter"], "tag": "team_heal_excluding_self", "aliases": ["Plo Koon"]},
    {"name": "Gauntlet Starfighter", "lookup_names": ["Gauntlet Starfighter"], "tag": "team_heal_excluding_self", "aliases": ["Gar Saxon", "Imperial Super Commando"]},
    {"name": "Jedi Consular's Starfighter", "lookup_names": ["Jedi Consular's Starfighter"], "tag": "team_heal_excluding_self", "aliases": ["Jedi Consular"]},

    # Conditional Enemy Dispel (check 16)
    {"name": "Ebon Hawk", "lookup_names": ["Ebon Hawk"], "tag": "enemy_dispel", "aliases": ["Carth Onasi", "T3-M4"]},
    {"name": "Ahsoka Tano's Jedi Starfighter", "lookup_names": ["Ahsoka Tano's Jedi Starfighter"], "tag": "enemy_dispel", "aliases": ["Ahsoka Tano", "Ahsoka", "Snips"]},
    {"name": "Cassian's U-wing", "lookup_names": ["Cassian's U-wing"], "tag": "enemy_dispel", "aliases": ["Cassian Andor", "Jyn Erso", "K-2SO"]},

    # AOE (decision-tree check 15)
    {"name": "Kylo Ren's Command Shuttle", "lookup_names": ["Kylo Ren's Command Shuttle"], "tag": "aoe", "aliases": ["Kylo Ren", "Captain Phasma", "First Order Stormtrooper"]},
    {"name": "Geonosian Spy's Starfighter", "lookup_names": ["Geonosian Spy's Starfighter"], "tag": "aoe", "aliases": ["Geonosian Spy"]},
    {"name": "Ghost", "lookup_names": ["Ghost"], "tag": "aoe", "aliases": ["Hera Syndulla", "Kanan Jarrus", "Garazeb Zeb Orrelios", "Zeb Orrelios", "Chopper"]},
    {"name": "IG-2000", "lookup_names": ["IG-2000"], "tag": "aoe", "aliases": ["IG-88"]},
    {"name": "TIE Advanced x1", "base_id": "TIEADVANCED", "lookup_names": ["TIE Advanced x1", "TIE Advanced"], "tag": "aoe", "aliases": ["Darth Vader"]},
    {"name": "TIE Reaper", "lookup_names": ["TIE Reaper"], "tag": "aoe", "aliases": ["Death Trooper", "Shoretrooper"]},
    {"name": "Umbaran Starfighter", "lookup_names": ["Umbaran Starfighter"], "tag": "aoe", "aliases": ["CT-5555", "Fives"]},
    {"name": "Xanadu Blood", "lookup_names": ["Xanadu Blood"], "tag": "aoe", "aliases": ["Cad Bane"]},

    # Conditional Kill (checks 11 and 17)
    {"name": "TIE Silencer", "lookup_names": ["TIE Silencer"], "tag": "kill", "aliases": ["Kylo Ren", "Kylo Ren (Unmasked)"]},
    {"name": "Vulture Droid", "lookup_names": ["Vulture Droid"], "tag": "kill", "aliases": []},
    {"name": "Poe Dameron's X-wing", "lookup_names": ["Poe Dameron's X-wing"], "tag": "kill", "aliases": ["Poe Dameron", "Poe"]},
    {"name": "Biggs Darklighter's X-wing", "lookup_names": ["Biggs Darklighter's X-wing"], "tag": "kill", "aliases": ["Biggs Darklighter", "Biggs"]},

    # Damage (decision-tree check 18)
    {"name": "Geonosian Soldier's Starfighter", "lookup_names": ["Geonosian Soldier's Starfighter"], "tag": "damage", "aliases": ["Geonosian Soldier"]},
    {"name": "Anakin's Eta-2 Starfighter", "base_id": "JEDISTARFIGHTERANAKIN", "lookup_names": ["Anakin's Eta-2 Starfighter"], "tag": "damage", "aliases": ["Jedi Knight Anakin", "Anakin Skywalker"]},
    {"name": "Rey's Millennium Falcon", "base_id": "MILLENNIUMFALCONEP7", "lookup_names": ["Rey's Millennium Falcon"], "tag": "damage", "aliases": ["Rey (Scavenger)", "Rey", "Finn"]},
    {"name": "Lando's Millennium Falcon", "lookup_names": ["Lando's Millennium Falcon"], "tag": "damage", "aliases": ["Young Lando Calrissian", "Lando Calrissian", "L3-37"]},
    {"name": "TIE Dagger", "lookup_names": ["TIE Dagger"], "tag": "damage", "aliases": ["Sith Trooper"]},
    {"name": "First Order TIE Fighter", "lookup_names": ["First Order TIE Fighter"], "tag": "damage", "aliases": ["First Order TIE Pilot"]},
    {"name": "Imperial TIE Fighter", "lookup_names": ["Imperial TIE Fighter"], "tag": "damage", "aliases": ["TIE Fighter Pilot", "Imperial TIE Pilot"]},
    {"name": "Bistan's U-wing", "lookup_names": ["Bistan's U-wing"], "tag": "damage", "aliases": ["Bistan", "Scarif Rebel Pathfinder"]},
    {"name": "Resistance X-wing", "lookup_names": ["Resistance X-wing"], "tag": "damage", "aliases": ["Resistance Pilot"]},

    # Default Special (decision-tree check 20)
    {"name": "Rex's ARC-170", "lookup_names": ["Rex's ARC-170"], "tag": "default_special", "aliases": ["Captain Rex", "Rex", "CT-7567"]},
    {"name": "TIE Echelon", "lookup_names": ["TIE Echelon", "First Order TIE Echelon"], "tag": "default_special", "aliases": ["First Order Officer"]},
    {"name": "Punishing One", "lookup_names": ["Punishing One"], "tag": "default_special", "aliases": ["Dengar"]},
    {"name": "First Order SF TIE Fighter", "lookup_names": ["First Order SF TIE Fighter", "First Order TIE Fighter (Special Forces)"], "tag": "default_special", "aliases": ["First Order SF TIE Pilot", "Special Forces TIE Pilot"]},

    # None — ships without a generic reinforcement tag; deliberately dead last in this planner.
    {"name": "Fury-class Interceptor", "lookup_names": ["Fury-class Interceptor"], "tag": "none", "aliases": ["Darth Malgus"]},
    {"name": "Marauder", "lookup_names": ["Marauder"], "tag": "none", "aliases": ["Tech", "Hunter", "Wrecker"]},
    {"name": "Raven's Claw", "lookup_names": ["Raven's Claw"], "tag": "none", "aliases": ["Kyle Katarn"]},
    {"name": "Scimitar", "lookup_names": ["Scimitar", "Sith Infiltrator"], "tag": "none", "aliases": ["Darth Maul"]},
    {"name": "Imperial TIE Bomber", "lookup_names": ["Imperial TIE Bomber"], "tag": "none", "aliases": []},
    {"name": "Scythe", "lookup_names": ["Scythe"], "tag": "none", "aliases": ["Grand Inquisitor", "Fifth Brother"]},
    {"name": "TIE Defender", "lookup_names": ["TIE Defender"], "tag": "none", "aliases": ["Iden Versio"]},
]

FLEET_PRIORITY_TAG_META = {
    "priority": {"label": "Priority", "order": 2, "conditional": False},
    "reinforce": {"label": "Reinforce", "order": 3, "conditional": False},
    "team_heal_excluding_self": {"label": "Team Heal", "order": 8, "conditional": True},
    "aoe": {"label": "AOE", "order": 15, "conditional": False},
    "kill": {"label": "Kill", "order": 11, "conditional": True},
    "enemy_dispel": {"label": "Enemy Dispel", "order": 16, "conditional": True},
    "damage": {"label": "Damage", "order": 18, "conditional": False},
    "default_special": {"label": "Default Special", "order": 20, "conditional": False},
    "none": {"label": "None", "order": 21, "conditional": False},
}
REFRESH_REFILL_SECONDS = 300
VISITOR_COOKIE_NAME = "__Host-raid_hub_visitor"  # functional refresh-quota cookie; not used for analytics
ACTIVITY_VISITOR_COOKIE_NAME = "__Host-raid_hub_activity_visitor"
ACTIVITY_SESSION_COOKIE_NAME = "__Host-raid_hub_activity_session"
ACTIVITY_LOG_PATH = DATA_DIR / "security" / "activity.jsonl"
ACTIVITY_VISITOR_MAX_AGE = 365 * 24 * 60 * 60
_ACTIVITY_WRITE_LOCK = threading.Lock()
MAX_JSON_CACHE_BYTES = 160 * 1024 * 1024
MAX_COMLINK_RESPONSE_BYTES = 64 * 1024 * 1024
GAMEDATA_CACHE_TTL = 6 * 60 * 60
PORTRAIT_DATA_CACHE_TTL = 24 * 60 * 60
ALLOWED_EXTERNAL_HOSTS = {
    "game-assets.swgoh.gg",
    "swgoh.gg",
    "www.swgoh.gg",
    "raw.githubusercontent.com",
}

# Maintenance can be toggled at runtime with a flag file in the container's
# writable temporary filesystem. DATA_DIR is intentionally not used here:
# production mounts it read-only to protect persistent account/cache/security data.
# Set RAIDHUB_MAINTENANCE_FLAG_FILE to a different writable path when desired.
MAINTENANCE_FLAG_FILE = Path(os.environ.get(
    "RAIDHUB_MAINTENANCE_FLAG_FILE",
    "/tmp/raid-hub-maintenance.enabled",
))
MAINTENANCE_TRUE_VALUES = {"1", "true", "yes", "on"}


def maintenance_mode_enabled():
    """Return whether the public site should show its maintenance page."""
    env_value = os.environ.get("RAIDHUB_MAINTENANCE_MODE", "").strip().lower()
    if env_value in MAINTENANCE_TRUE_VALUES:
        return True
    try:
        return MAINTENANCE_FLAG_FILE.is_file()
    except OSError:
        return False

# Canonical roster names are server-owned. Visitors cannot generate arbitrary raid-cache variants.
RAID_NAMES = (
    "Darth Jar Jar", "The Ronin", "Yoda (Dark Side Vision)", "Darth Vader (Duel's End)",
    "Inquisitor Barriss", "Maul (Hate-Fueled)", "Stormtrooper Luke", "Cassian Andor (Undercover)",
    "Kleya Marki", "Vel Sartha", "Cinta Kaz", "Starkiller (Luke Concept)", "IG-90",
    "Asajj Ventress (Dark Disciple)", "4-LOM", "Zuckuss", "Jaxxon", "Mercenary Guard Droid (B1)",
    "Major Partagaz", "Dedra Meero", "KX Security Droid", "Snowtrooper Commander",
    "Stormtrooper (Concept)", "The Mandalorian and Grogu", "Zeb Orrelios (New Republic Pilot)",
    "Grogu & Anzellans", "Mara Jade Skywalker", "Yoda & Chewie", "Captain Carson Teva",
    "R5-D4", "Rotta the Hutt", "Colonel Ward", "Adelphi Ranger",
)

# A single Session gives connection pooling without trusting proxy settings inherited from a host.
HTTP = requests.Session()
HTTP.trust_env = False
GAMEDATA_PORTRAITS = "https://raw.githubusercontent.com/swgoh-utils/gamedata/main/playerPortrait.json"
GAMEDATA_GUILD_BANNER = "https://raw.githubusercontent.com/swgoh-utils/gamedata/main/guildBanner.json"
GAMEDATA_SKILLS = "https://raw.githubusercontent.com/swgoh-utils/gamedata/main/skill.json"
GAMEDATA_ABILITIES = "https://raw.githubusercontent.com/swgoh-utils/gamedata/main/ability.json"
GAMEDATA_EFFECTS = "https://raw.githubusercontent.com/swgoh-utils/gamedata/main/effect.json.br"
GAMEDATA_EFFECT_PRIORITY = "https://raw.githubusercontent.com/swgoh-utils/gamedata/main/effectIconPriority.json"
# gamedata now ships units only as a brotli-compressed file; the old units.json URL returns 404
GAMEDATA_UNITS = "https://raw.githubusercontent.com/swgoh-utils/gamedata/main/units.json.br"
GAMEDATA_UNITS_PVE = "https://raw.githubusercontent.com/swgoh-utils/gamedata/main/units_pve.json.br"

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 32 * 1024
_player_cache = {}           # ally code -> (timestamp, result)
_loc = {"version": None, "table": {}}


def _ensure_data_directories():
    for directory in (
        GAME_ICON_CACHE_DIR, GAMEDATA_CACHE_DIR, ACCOUNT_DATA_CACHE_DIR,
        GUILD_MEMBER_CACHE_DIR, REFRESH_QUOTA_DB.parent,
    ):
        directory.mkdir(parents=True, exist_ok=True)


def _resolve_public_host(hostname):
    """Reject non-public DNS answers before the server makes an outbound request."""
    try:
        answers = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError("External host could not be resolved") from exc
    addresses = {item[4][0].split("%", 1)[0] for item in answers}
    if not addresses:
        raise ValueError("External host has no address")
    for value in addresses:
        address = ipaddress.ip_address(value)
        if not address.is_global:
            raise ValueError("External host resolved to a non-public address")


def safe_external_get(url, *, timeout=10, stream=False, allowed_hosts=None):
    """HTTPS-only GET with an exact hostname allowlist, public DNS checks and safe redirects."""
    hosts = allowed_hosts or ALLOWED_EXTERNAL_HOSTS
    current = str(url or "")
    for _ in range(4):
        parsed = urlparse(current)
        hostname = (parsed.hostname or "").lower().rstrip(".")
        if parsed.scheme != "https" or hostname not in hosts or parsed.username or parsed.password:
            raise ValueError("Blocked untrusted external URL")
        if parsed.port not in (None, 443):
            raise ValueError("Blocked non-standard external port")
        _resolve_public_host(hostname)
        response = HTTP.get(
            current, timeout=timeout, headers=UA, stream=stream,
            allow_redirects=False,
        )
        if response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get("Location")
            response.close()
            if not location:
                raise ValueError("External redirect has no destination")
            current = urljoin(current, location)
            continue
        return response
    raise ValueError("Too many external redirects")


def _read_response_limited(response, max_bytes):
    """Read an HTTP response incrementally and refuse oversized upstream bodies."""
    declared = response.headers.get("Content-Length")
    if declared:
        try:
            if int(declared) > max_bytes:
                raise ValueError("Upstream response exceeded the configured size limit")
        except (TypeError, ValueError) as exc:
            if isinstance(exc, ValueError) and "size limit" in str(exc):
                raise
            # A malformed Content-Length is not trusted; the streaming limit below still applies.
    chunks = []
    total = 0
    for chunk in response.iter_content(chunk_size=64 * 1024):
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise ValueError("Upstream response exceeded the configured size limit")
        chunks.append(chunk)
    return b"".join(chunks)


def _atomic_write(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with temp.open("wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def cached_external_bytes(cache_key, url, *, ttl=GAMEDATA_CACHE_TTL, timeout=30, max_bytes=MAX_JSON_CACHE_BYTES):
    """Persist trusted upstream data on the host and use stale data if the source is temporarily down."""
    safe_key = re.sub(r"[^A-Za-z0-9._-]+", "_", str(cache_key))[:100]
    path = GAMEDATA_CACHE_DIR / f"{safe_key}.bin"
    if path.is_file():
        try:
            if time.time() - path.stat().st_mtime < ttl:
                data = path.read_bytes()
                if len(data) <= max_bytes:
                    return data
        except OSError:
            pass
    try:
        response = safe_external_get(url, timeout=timeout, stream=True)
        response.raise_for_status()
        try:
            data = _read_response_limited(response, max_bytes)
        finally:
            response.close()
        if not data:
            raise ValueError("Upstream data was empty")
        _atomic_write(path, data)
        return data
    except Exception:
        if path.is_file():
            stale = path.read_bytes()
            if stale and len(stale) <= max_bytes:
                print(f"[raid hub] Using persisted stale game data for {safe_key}.", flush=True)
                return stale
        raise


# ---------------------------------------------------------------- comlink helpers
def comlink(path, body):
    """Call the private Comlink service with a response-size ceiling."""
    response = HTTP.post(
        f"{COMLINK}{path}", json=body, timeout=(5, 25), stream=True,
        allow_redirects=False,
    )
    try:
        if 300 <= response.status_code < 400:
            raise ValueError("Comlink returned an unexpected redirect")
        response.raise_for_status()
        try:
            payload = _read_response_limited(response, MAX_COMLINK_RESPONSE_BYTES)
        except ValueError as exc:
            # Include the upstream endpoint in the log so size-limit failures
            # can be traced to /player, /localization, /metadata, etc.
            raise ValueError(f"Comlink {path}: {exc}") from exc
        result = json.loads(payload)
        if not isinstance(result, dict):
            raise ValueError("Comlink returned an unexpected response type")
        return result
    finally:
        response.close()


def get_player_raw(code):
    return comlink("/player", {"payload": {"allyCode": code}, "enums": False})


def get_player_raw_by_id(player_id):
    return comlink("/player", {"payload": {"playerId": player_id}, "enums": False})


def get_arena_raw(code):
    return comlink("/getPlayerArena", {"payload": {"allyCode": code, "playerDetailsOnly": True}, "enums": False})


def get_guild_raw(guild_id):
    return comlink("/guild", {"payload": {"guildId": guild_id, "includeRecentGuildActivityInfo": False}, "enums": False})


def get_localization():
    """Load English localization from the persistent cache, updating it when Comlink reports a new game version."""
    if _loc["version"] and _loc["table"]:
        return _loc["table"]
    version = None
    try:
        meta = comlink("/metadata", {"payload": {}, "enums": False})
        version = str(meta.get("latestLocalizationBundleVersion") or "")
    except Exception:
        version = ""
    cache_path = GAMEDATA_CACHE_DIR / ("localization-" + hashlib.sha256(version.encode("utf-8")).hexdigest()[:20] + ".json") if version else None
    table = {}
    if cache_path and cache_path.is_file():
        try:
            saved = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                table = saved
        except (OSError, ValueError):
            table = {}
    if not table:
        if not version:
            raise RuntimeError("Game localization is unavailable and no persistent copy exists")
        # Comlink can return every language in the bundle by default. RaidHub
        # only uses English titles, so request ENG_US directly to keep the
        # unzipped response comfortably below our upstream response-size cap.
        localization_id = f"{version}:ENG_US"
        bundle = comlink("/localization", {"unzip": True, "payload": {"id": localization_id}, "enums": False})
        text = ""
        for name, content in bundle.items():
            if name.startswith(LANG_FILE) or name.startswith("Loc_ENG_US"):
                text = content
                break
        for line in text.splitlines():
            if line.startswith("#") or "|" not in line:
                continue
            key, _, value = line.partition("|")
            table[key.strip()] = value.strip()
        if not table:
            raise RuntimeError("The game localization bundle contained no usable entries")
        if cache_path:
            _atomic_write(cache_path, json.dumps(table, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    _loc["version"], _loc["table"] = version, table
    return table


# ---------------------------------------------------------------- mapping
def prettify(raw_id):
    """Last-resort title text from an id like 'PLAYERTITLE_GRAND_COMMANDER' -> 'Grand Commander'."""
    s = re.sub(r"^(player_?title_?)", "", str(raw_id), flags=re.I)
    return re.sub(r"[_\-]+", " ", s).strip().title() or "Unknown"


def resolve_title(player):
    tid = (player.get("selectedPlayerTitle") or {}).get("id")
    if not tid:
        return None
    try:
        table = get_localization()
        for key in (f"{tid}_NAME", f"{tid.upper()}_NAME", tid, tid.upper()):
            if key in table:
                return table[key]
    except Exception:
        pass
    return prettify(tid)


SKIP_KEYS = {"rosterUnit", "datacron", "unlockedPlayerTitle", "unlockedPlayerPortrait"}


def find_league(node, hinted=False):
    """Search the whole player JSON for a value under a key containing 'league' that names a GAC league."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k in SKIP_KEYS:
                continue
            r = find_league(v, hinted or "league" in k.lower())
            if r:
                return r
    elif isinstance(node, list):
        for v in node:
            r = find_league(v, hinted)
            if r:
                return r
    elif isinstance(node, str) and hinted:
        up = node.upper()
        for name in LEAGUE_NAMES:
            if name in up:
                return name
    return None


def league_hints(node, path="", out=None):
    """Every league/division/season/rank related field in the response (for debugging)."""
    out = [] if out is None else out
    if isinstance(node, dict):
        for k, v in node.items():
            if k not in SKIP_KEYS:
                league_hints(v, f"{path}.{k}" if path else k, out)
    elif isinstance(node, list):
        for i, v in enumerate(node[:6]):
            league_hints(v, f"{path}[{i}]", out)
    elif re.search(r"league|division|season|rank", path, re.I):
        out.append(f"{path} = {node}")
    return out[:40]


# ---------------------------------------------------------------- images
_probe_cache = {}       # url -> (ok, status), bounded to avoid unbounded growth
_PROBE_CACHE_LOCK = threading.Lock()
_portrait_data = {}     # filled once from the swgoh-utils gamedata repo


def probe(url):
    with _PROBE_CACHE_LOCK:
        cached = _probe_cache.get(url)
    if cached is not None:
        return cached
    ok, status = False, None
    try:
        r = safe_external_get(url, stream=True, timeout=5)
        status = r.status_code
        ok = status == 200 and r.headers.get("content-type", "").lower().startswith("image/")
        r.close()
    except Exception as e:
        status = type(e).__name__
    result = (ok, status)
    with _PROBE_CACHE_LOCK:
        _probe_cache[url] = result
        while len(_probe_cache) > 500:
            _probe_cache.pop(next(iter(_probe_cache)))
    return result


def pick_working(urls):
    """Test candidate URLs in parallel and return the first valid image URL."""
    urls = [u for u in dict.fromkeys(urls) if u]
    with ThreadPoolExecutor(8) as executor:
        results = list(executor.map(probe, urls))
    for url, (ok, _) in zip(urls, results):
        if ok:
            return url
    return None


def texture_urls(name):
    if not name:
        return []
    name = str(name)
    names = [name] if name.startswith("tex.") else [name, "tex." + name]
    return [f"https://game-assets.swgoh.gg/textures/{n}.png" for n in names]


def _guild_banner_catalog():
    """Return the small, versioned Comlink guild-banner catalogue from trusted game data."""
    raw = cached_external_bytes(
        "guild_banner", GAMEDATA_GUILD_BANNER,
        ttl=GAMEDATA_CACHE_TTL, timeout=20, max_bytes=8 * 1024 * 1024,
    )
    document = json.loads(raw)
    data = document.get("data", document) if isinstance(document, dict) else {}
    if not isinstance(data, dict):
        raise ValueError("Guild banner game data has an unexpected structure")
    return data


def _swgoh_color_to_css(value):
    """Convert game-data colors such as 0xA4DCFFFF into CSS hex colors."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if value.startswith("0x"):
        value = value[2:]
    if len(value) not in (6, 8) or not re.fullmatch(r"[0-9A-Fa-f]+", value):
        return None
    # The final byte is alpha; the guild emblem surface uses an opaque CSS color.
    return "#" + value[:6]


def guild_emblem_info(player_profiles, guild_profile=None):
    """Resolve the actual guild logo selected by either authorized player profile.

    Comlink returns an ID such as guild_icon_jedi, not a texture filename. The
    guildBanner game-data collection maps that ID to its real `uiLogo`/`logo`
    texture. Never substitute a generic SVG or unrelated profile symbol.
    """
    profiles = [profile for profile in (player_profiles or []) if isinstance(profile, dict)]
    guild_profile = guild_profile if isinstance(guild_profile, dict) else {}

    logo_id = next((str(profile.get("guildBannerLogo")) for profile in profiles
                    if profile.get("guildBannerLogo")), None)
    if not logo_id:
        logo_id = str(guild_profile.get("bannerLogoId") or guild_profile.get("guildBannerLogo") or "") or None

    icon_url = None
    if logo_id:
        try:
            catalog = _guild_banner_catalog()
            definitions = catalog.get("logoDefinition") or []
            definition = next((item for item in definitions
                               if isinstance(item, dict) and str(item.get("id", "")).casefold() == logo_id.casefold()), None)
            if definition:
                # uiLogo is the small, purpose-built icon used in guild/profile UI.
                textures = [definition.get("uiLogo"), definition.get("logo")]
                candidates = []
                for texture in textures:
                    if isinstance(texture, str) and texture:
                        candidates.extend(texture_urls(texture))
                icon_url = pick_working(candidates) if candidates else None
            elif logo_id.startswith("tex."):
                icon_url = pick_working(texture_urls(logo_id))
            if not icon_url:
                print(f"[raid hub] No guild-banner texture resolved for logo id {logo_id!r}.", flush=True)
        except Exception as exc:
            print(f"[raid hub] Guild emblem resolution failed for {logo_id!r}: {type(exc).__name__}: {exc}", flush=True)

    color_id = next((str(profile.get("guildBannerColor")) for profile in profiles
                     if profile.get("guildBannerColor")), None)
    if not color_id:
        color_id = str(guild_profile.get("bannerColorId") or "") or None
    background_color = tint_color = None
    if color_id:
        try:
            catalog = _guild_banner_catalog()
            color = next((item for item in (catalog.get("color") or [])
                          if isinstance(item, dict) and str(item.get("id", "")).casefold() == color_id.casefold()), None)
            if color:
                background_color = _swgoh_color_to_css(color.get("backgroundColor"))
                tint_color = _swgoh_color_to_css(color.get("tintColor"))
        except Exception:
            pass

    return {
        "icon_url": icon_url,
        "background_color": background_color,
        "tint_color": tint_color,
        "logo_id": logo_id,
        "color_id": color_id,
    }


def unit_urls(base_id, thumb=None):
    """Portrait candidates, best first. `thumb` is the game's own texture name (e.g. 'tex.charui_ig-90') from gamedata:
    it can't be guessed from the base id (IG90 -> ig-90, BISHOP -> colonelward, RACCOON -> rotta ...)."""
    if not base_id:
        return []
    b = str(base_id).split(":")[0].lower()
    urls = texture_urls(thumb) if thumb else []
    return urls + [f"https://swgoh.gg/game-asset/u/{b}/", f"https://game-assets.swgoh.gg/textures/tex.charui_{b}.png"]


def abs_url(u):
    """Accept only HTTPS portrait URLs on SWGOH.gg; never fetch arbitrary upstream URLs."""
    if not isinstance(u, str) or not u.strip():
        return None
    value = u.strip()
    if value.startswith("//"):
        value = "https:" + value
    elif value.startswith("/"):
        value = "https://swgoh.gg" + value
    parsed = urlparse(value)
    if parsed.scheme != "https" or (parsed.hostname or "").lower().rstrip(".") not in {"swgoh.gg", "www.swgoh.gg"}:
        return None
    if parsed.username or parsed.password or parsed.port not in (None, 443):
        return None
    return value


def find_entry(data, wanted, depth=0):
    """Tolerant lookup of one definition (by id) inside a gamedata json of unknown layout."""
    w = str(wanted).lower()
    if depth > 4:
        return None
    if isinstance(data, dict):
        for k, v in data.items():
            if str(k).lower() == w:
                return v if isinstance(v, dict) else {"icon": v}
        if str(data.get("id", "")).lower() == w:
            return data
        for v in data.values():
            if isinstance(v, (dict, list)):
                r = find_entry(v, wanted, depth + 1)
                if r:
                    return r
    elif isinstance(data, list):
        for item in data:
            r = find_entry(item, wanted, depth + 1)
            if r:
                return r
    return None


def portrait_icon_name(portrait_id):
    if not portrait_id:
        return None
    try:
        if not _portrait_data:
            raw = cached_external_bytes("player_portraits", GAMEDATA_PORTRAITS, ttl=PORTRAIT_DATA_CACHE_TTL, timeout=20)
            _portrait_data["d"] = json.loads(raw)
        entry = find_entry(_portrait_data["d"], portrait_id)
        if entry:
            for key in ("icon", "iconKey", "image"):
                if isinstance(entry.get(key), str):
                    return entry[key]
            for v in entry.values():
                if isinstance(v, str) and v.startswith("tex."):
                    return v
    except Exception:
        pass
    return None


def get_gg(code):
    """Optional fallback: swgoh.gg's public player json (unofficial, may need a key / be blocked)."""
    try:
        r = safe_external_get(f"https://swgoh.gg/api/player/{code}/", timeout=8, stream=True)
        try:
            if r.status_code == 200:
                payload = _read_response_limited(r, 8 * 1024 * 1024)
                parsed = json.loads(payload)
                return parsed.get("data", {}) or {} if isinstance(parsed, dict) else {}
        finally:
            r.close()
    except Exception:
        pass
    return {}


def build_player(code):
    raw = get_player_raw(code)

    # --- guild
    guild_name, members, guild_member_league = raw.get("guildName") or "No guild", 0, None
    guild_profile = {}
    if raw.get("guildId"):
        try:
            g = _guild_payload(get_guild_raw(raw["guildId"]))
            for m in g.get("member", []):
                if m.get("playerId") == raw.get("playerId"):
                    guild_member_league = find_league(m) or (str(m.get("leagueId")).upper() if m.get("leagueId") else None)
            guild_profile = g.get("profile", {}) if isinstance(g.get("profile"), dict) else {}
            guild_name = guild_profile.get("name", guild_name)
            members = guild_profile.get("memberCount", len(g.get("member", [])))
        except Exception:
            pass

    # --- league (search whole response; swgoh.gg as backup)
    league = find_league(raw) or guild_member_league
    hints = league_hints(raw)
    if not league:
        try:
            arena = get_arena_raw(code)
            league = find_league(arena)
            hints += ["(arena) " + h for h in league_hints(arena)]
        except Exception:
            pass
    gg = {}
    portrait_id = (raw.get("selectedPlayerPortrait") or {}).get("id")
    icon_name = portrait_icon_name(portrait_id)

    # --- player icon
    icon_candidates = texture_urls(icon_name)
    icon = pick_working(icon_candidates) if icon_candidates else None
    if not icon or not league:
        gg = get_gg(code)
    if not league and gg.get("league_name"):
        league = str(gg["league_name"]).upper()
    if not league:
        print(f"[raid hub] league NOT found for {code}. League-related fields in the response:")
        for h in hints or ["(none at all)"]:
            print("    ", h)
    if not icon and gg.get("portrait_image"):
        icon = pick_working([abs_url(gg["portrait_image"])])

    # --- big right-hand image: arena squad leader, else the player icon
    portrait = icon      # the faded art on the right is the player's own portrait, the same image as the icon next to the name
    if not icon:
        icon = portrait

    # --- actual guild emblem, resolved from this player's Comlink guild-banner ID
    guild_emblem = guild_emblem_info([raw], guild_profile)

    return {
        "code": code,
        "name": raw.get("name", "Unknown"),
        "title": resolve_title(raw) or "No title",
        "league": league,
        "icon": icon,
        "portrait": portrait,
        "guild": {
            "name": guild_name, "members": members,
            "iconUrl": guild_emblem["icon_url"],
            "iconBackground": guild_emblem["background_color"],
            "iconTint": guild_emblem["tint_color"],
        },
    }



# ---------------------------------------------------------------- raid roster
_raid_cache = {}             # ally code -> (timestamp, result)


def norm_name(text):
    text = re.sub(r"\[[^\]]*\]", "", str(text)).replace("\u2019", "'")
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def unit_name_index():
    """normalised English unit name -> [base ids], built from the localization table (keys look like UNIT_<BASEID>_NAME)."""
    table = get_localization()
    if _loc.get("idx_version") == _loc["version"] and _loc.get("idx"):
        return _loc["idx"]
    idx = {}
    for key, value in table.items():
        m = re.fullmatch(r"UNIT_([A-Z0-9_]+)_NAME", key)
        if m:
            idx.setdefault(norm_name(value), []).append(m.group(1))
    _loc["idx"], _loc["idx_version"] = idx, _loc["version"]
    return idx


_skills = {"zeta": None, "by_id": None, "failed_at": 0}


def get_zeta_table():
    """Skill id -> zeta tier index. The same download also feeds Strategy's ability lookup."""
    if _skills["zeta"] is not None:
        return _skills["zeta"]
    if time.time() - _skills["failed_at"] < 600:
        return None
    try:
        raw = cached_external_bytes("skill", GAMEDATA_SKILLS, ttl=GAMEDATA_CACHE_TTL, timeout=40)
        data = json.loads(raw)
        if isinstance(data, dict):
            data = data.get("skill") or data.get("data") or [dict(v, id=v.get("id", k)) if isinstance(v, dict) else v for k, v in data.items()]
        table, by_id = {}, {}
        for e in data:
            if not isinstance(e, dict) or not e.get("id"):
                continue
            by_id[str(e["id"])] = e
            tiers = e.get("tier") or e.get("tiers") or []
            for i, t in enumerate(tiers):
                if isinstance(t, dict) and t.get("isZetaTier"):
                    table[e["id"]] = i
                    break
        if not by_id:
            raise ValueError("no skills found in skill data")
        _skills["by_id"] = by_id
        _skills["zeta"] = table
        return table
    except Exception as ex:
        print(f"[raid hub] zeta table unavailable: {ex}")
        _skills["failed_at"] = time.time()
        return None


def count_zetas(u, table):
    have = total = 0
    for sk in u.get("skill") or []:
        z = table.get(sk.get("id"))
        if z is not None:
            total += 1
            if (sk.get("tier") or 0) >= z:      # unit skill tier is 0-based
                have += 1
    return {"have": have, "total": total}


_units = {"t": None, "failed_at": 0}
_pve_units = {"t": None, "failed_at": 0}
_fleet_ship_catalog_cache = {"data": None, "built_at": 0}
_FLEET_SHIP_CATALOG_LOCK = threading.Lock()
FLEET_SHIP_CATALOG_TTL = 6 * 60 * 60


def get_skill_catalog():
    """All skill rows keyed by id. Loading this also populates the existing zeta lookup."""
    get_zeta_table()
    return _skills.get("by_id") or {}


def _brotli_decompress(raw):
    try:
        import brotli
    except ImportError:
        import brotlicffi as brotli          # alternative package name
    return brotli.decompress(raw)


def get_unit_table():
    """base id -> {'side': 'ls'/'ds'/None, 'thumb': 'tex.charui_...'} from the gamedata units file (forceAlignment 2 = light,
    3 = dark). Cached; retried 10 min after a failure. None if unavailable (portraits then fall back to guessed names)."""
    if _units["t"] is not None:
        return _units["t"]
    if time.time() - _units["failed_at"] < 600:
        return None
    try:
        raw = cached_external_bytes("units", GAMEDATA_UNITS, ttl=GAMEDATA_CACHE_TTL, timeout=75)
        try:
            data = json.loads(raw)                             # in case it is ever served uncompressed
        except ValueError:
            data = json.loads(_brotli_decompress(raw))
        data = data.get("data") if isinstance(data, dict) else data
        table = {}
        for e in data or []:
            base = e.get("baseId") if isinstance(e, dict) else None
            if not base:
                continue
            t = table.setdefault(str(base), {
                "side": None, "thumb": None, "char": e.get("combatType") == 1,
                "skillRefs": [], "directAbilityRefs": {},
            })
            fa = str(e.get("forceAlignment", "")).upper()
            if fa in ("2", "LIGHT", "FORCEALIGNMENT_LIGHT"):
                t["side"] = "ls"
            elif fa in ("3", "DARK", "FORCEALIGNMENT_DARK"):
                t["side"] = "ds"
            if e.get("thumbnailName") and not t["thumb"]:
                t["thumb"] = e["thumbnailName"]
            if not t["skillRefs"]:
                refs = e.get("skillReferenceList") or e.get("skillReference") or e.get("skillList") or []
                if isinstance(refs, list):
                    t["skillRefs"] = refs
            # These references live directly on the units definition, not in
            # the skill collection. In particular, Basic attacks are exposed as
            # units.basicAttackRef -> ability.id and have no skillType row.
            # Merge refs across duplicate unit definitions instead of depending
            # on whichever variant happened to be encountered first.
            for key in ("basicAttackRef", "limitBreakRef", "leaderAbilityRef", "uniqueAbilityRef"):
                reference_id = _ref_id(e.get(key))
                if reference_id:
                    t["directAbilityRefs"].setdefault(key, reference_id)
        if not table:
            raise ValueError("no units found in units data")
        _units["t"] = table
        return table
    except Exception as ex:
        print(f"[raid hub] unit data unavailable (portraits use guessed names, teams a default side): {ex}")
        _units["failed_at"] = time.time()
        return None


def _strip_fleet_name_formatting(value):
    """Remove presentation-only BBCode tags from localized ship names."""
    text = str(value or "")
    return re.sub(r"\[/?(?:i|b|u)\]", "", text, flags=re.IGNORECASE).strip()


def _fleet_ship_catalog():
    """Build the fixed, non-capital reinforcement roster and persist its ship portraits locally."""
    now = time.time()
    cached = _fleet_ship_catalog_cache.get("data")
    if cached and now - _fleet_ship_catalog_cache.get("built_at", 0) < FLEET_SHIP_CATALOG_TTL:
        return cached
    with _FLEET_SHIP_CATALOG_LOCK:
        now = time.time()
        cached = _fleet_ship_catalog_cache.get("data")
        if cached and now - _fleet_ship_catalog_cache.get("built_at", 0) < FLEET_SHIP_CATALOG_TTL:
            return cached

        unit_table = get_unit_table()
        if not unit_table:
            raise RuntimeError("Fleet ship game data is unavailable")
        localization = get_localization()
        normalized_units = {}
        for base_id, unit in unit_table.items():
            if unit.get("char"):
                continue
            name = localization.get(f"UNIT_{str(base_id).upper()}_NAME")
            if not name:
                continue
            normalized_units.setdefault(norm_name(name), []).append((str(base_id), unit, name))

        prepared = []
        missing_matches = []
        for spec in FLEET_PRIORITY_SHIPS:
            match = None
            explicit_base_id = spec.get("base_id")
            if explicit_base_id and explicit_base_id in unit_table:
                unit = unit_table[explicit_base_id]
                localized_name = localization.get(f"UNIT_{explicit_base_id}_NAME") or spec["name"]
                match = (explicit_base_id, unit, localized_name)
            else:
                for candidate in spec.get("lookup_names", [spec["name"]]):
                    choices = normalized_units.get(norm_name(candidate)) or []
                    if choices:
                        # Prefer a record with a thumbnail when duplicate definitions exist.
                        match = next((entry for entry in choices if entry[1].get("thumb")), choices[0])
                        break
            base_id, unit, localized_name = match if match else (None, {}, None)
            if not match:
                missing_matches.append(spec["name"])
            row = {
                "id": base_id or re.sub(r"[^A-Za-z0-9]+", "_", spec["name"]).strip("_").upper(),
                "baseId": base_id,
                "name": _strip_fleet_name_formatting(localized_name or spec["name"]),
                "localizedName": _strip_fleet_name_formatting(localized_name or spec["name"]),
                "canonicalName": spec["name"],
                "tag": spec["tag"],
                "tagLabel": FLEET_PRIORITY_TAG_META.get(spec["tag"], {}).get("label", "None"),
                "treeOrder": FLEET_PRIORITY_TAG_META.get(spec["tag"], {}).get("order", 21),
                "conditional": bool(FLEET_PRIORITY_TAG_META.get(spec["tag"], {}).get("conditional", False)),
                "aliases": list(spec.get("aliases") or []),
                "thumbnail": unit.get("thumb"),
                "imageUrl": None,
                "available": bool(match),
            }
            prepared.append(row)

        # Ship textures are cached in /data/cache/icons. The browser only sees
        # our local /raid/icons URLs, so each PNG is fetched from the game asset
        # host once per persistent VM cache, not once per visitor.
        icon_names = list(dict.fromkeys(row["thumbnail"] for row in prepared if row.get("thumbnail")))
        def cache_fleet_icon(icon_name):
            if _cached_game_icon_url(icon_name):
                return icon_name, True
            if _game_icon_failure_is_in_cooldown(icon_name):
                return icon_name, False
            success = _cache_one_game_icon(icon_name)
            if success:
                _GAME_ICON_CACHE_FAILURES.pop(icon_name, None)
            else:
                _GAME_ICON_CACHE_FAILURES[icon_name] = {
                    "failedAt": int(time.time()),
                    "reason": "Fleet ship portrait could not be cached from the verified game texture URL.",
                }
            return icon_name, success

        if icon_names:
            with ThreadPoolExecutor(max_workers=10) as executor:
                list(executor.map(cache_fleet_icon, icon_names))
            _save_game_icon_cache_manifest()

        for row in prepared:
            icon_name = row.get("thumbnail")
            local_icon = _cached_game_icon_url(icon_name) if icon_name else None
            # If server-side caching is unavailable for a particular texture, let the
            # browser try the same trusted game-asset URLs as a last-resort display fallback.
            # Successfully cached icons always use the local /raid/icons route.
            fallback_icons = _game_asset_urls(icon_name) if icon_name and not local_icon else []
            row["imageUrl"] = local_icon or (fallback_icons[0] if fallback_icons else None)
            row["imageFallbackUrls"] = fallback_icons[1:] if fallback_icons and not local_icon else []
        result = {
            "ships": sorted(prepared, key=lambda row: row["name"].casefold()),
            "missingMatches": missing_matches,
            "portraitCount": sum(1 for row in prepared if row.get("imageUrl")),
            "shipCount": len(prepared),
            "priorityTags": FLEET_PRIORITY_TAG_META,
        }
        _fleet_ship_catalog_cache.update({"data": result, "built_at": now})
        if missing_matches:
            print("[raid hub] Fleet Priority could not match these ship names to current game data: " + ", ".join(missing_matches), flush=True)
        print(
            f"[raid hub] Fleet ship portraits cached: {result['portraitCount']}/{result['shipCount']} local.",
            flush=True,
        )
        return result


def get_pve_unit_table():
    """Return PVE/summoned unit definitions indexed by baseId and summon definition ID.

    SWGOH.GG identifies R5-D56's summon as
    PVE_R5D56:R5D56_SUMMON_SCALAR_1. PVE rows can expose that identifier in
    `id` while `baseId` identifies the inherited/parent unit, so indexing only
    by baseId silently loses the summon-specific ability list.
    """
    if _pve_units["t"] is not None:
        return _pve_units["t"]
    if time.time() - _pve_units["failed_at"] < 600:
        return None
    try:
        rows = _download_gamedata_json(
            [GAMEDATA_UNITS_PVE, GAMEDATA_UNITS_PVE[:-3]],
            "units_pve", compressed=True,
        )
        table = {}

        def add_row(key, entry):
            if not key:
                return
            item = table.setdefault(str(key), {
                "side": None, "thumb": None, "char": entry.get("combatType") == 1,
                "skillRefs": [], "directAbilityRefs": {}, "definitionIds": [],
            })
            if entry.get("thumbnailName") and not item["thumb"]:
                item["thumb"] = entry["thumbnailName"]
            refs = entry.get("skillReferenceList") or entry.get("skillReference") or entry.get("skillList") or []
            if isinstance(refs, list):
                known = {_ref_id(ref) for ref in item["skillRefs"]}
                for ref in refs:
                    ref_id = _ref_id(ref)
                    if ref_id and ref_id not in known:
                        item["skillRefs"].append(ref)
                        known.add(ref_id)
            for ref_name in ("basicAttackRef", "limitBreakRef", "leaderAbilityRef", "uniqueAbilityRef"):
                reference_id = _ref_id(entry.get(ref_name))
                if reference_id:
                    item["directAbilityRefs"].setdefault(ref_name, reference_id)
            definition_id = entry.get("id") or entry.get("definitionId")
            if definition_id and str(definition_id) not in item["definitionIds"]:
                item["definitionIds"].append(str(definition_id))

        for entry in rows or []:
            if not isinstance(entry, dict):
                continue
            # Index by every stable identifier. In particular, keep the prefix
            # before ':' so PVE_R5D56 resolves independently of its scalar variant.
            add_row(entry.get("baseId"), entry)
            definition_id = entry.get("id") or entry.get("definitionId")
            if definition_id:
                definition_id = str(definition_id)
                add_row(definition_id, entry)
                add_row(definition_id.split(":", 1)[0], entry)
        if not table:
            raise ValueError("no PVE unit definitions found")
        _pve_units["t"] = table
        r5 = table.get("PVE_R5D56")
        if r5:
            print(
                f"[raid hub] R5-D56 PVE definition found: "
                f"{len(r5.get('skillRefs') or [])} skill refs, "
                f"{len(r5.get('directAbilityRefs') or {})} direct ability refs.",
                flush=True,
            )
        else:
            print("[raid hub] R5-D56 definition PVE_R5D56 was not found in units_pve data.", flush=True)
        return table
    except Exception as exc:
        print(f"[raid hub] PVE unit data unavailable (summoned-unit ability icons may be missing): {exc}", flush=True)
        _pve_units["failed_at"] = time.time()
        return None


def _collection_rows(payload, collection_name):
    """Accept the gamedata repo's {version, data:[...]} format and older named/map wrappers."""
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    candidates = (collection_name, "data", "items", "definitions")
    for key in candidates:
        value = payload.get(key)
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            rows = []
            for item_id, item in value.items():
                if isinstance(item, dict):
                    row = dict(item)
                    row.setdefault("id", item_id)
                    rows.append(row)
            if rows:
                return rows
    # Some collection exports are direct id -> definition dictionaries.
    rows = []
    for item_id, item in payload.items():
        if isinstance(item, dict):
            row = dict(item)
            row.setdefault("id", item_id)
            rows.append(row)
    return rows


def _download_gamedata_json(urls, collection_name, compressed=False):
    last_error = None
    for url_index, url in enumerate(urls):
        try:
            cache_key = f"{collection_name}_{url_index}_" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
            raw = cached_external_bytes(cache_key, url, ttl=GAMEDATA_CACHE_TTL, timeout=75)
            try:
                payload = json.loads(raw)
            except (ValueError, UnicodeDecodeError):
                if compressed or url.endswith(".br"):
                    payload = json.loads(_brotli_decompress(raw))
                else:
                    raise
            rows = _collection_rows(payload, collection_name)
            if rows:
                return rows
            # effectIconPriority is a plain list of strings rather than object rows.
            if collection_name == "effectIconPriority" and isinstance(payload, list):
                return payload
            raise ValueError(f"{collection_name} collection is empty")
        except Exception as ex:
            last_error = ex
    raise RuntimeError(f"Could not load {collection_name}: {last_error}")


def _game_asset_urls(icon_name):
    """Return current SWGOH asset-host URLs with a legacy /textures fallback."""
    if not icon_name:
        return []
    key = str(icon_name).strip()
    if key.lower().endswith(".png"):
        key = key[:-4]
    names = [key] if key.startswith("tex.") else ["tex." + key, key]
    urls = []
    for name in names:
        urls.extend((
            f"https://game-assets.swgoh.gg/{name}.png",
            f"https://game-assets.swgoh.gg/textures/{name}.png",
        ))
    return list(dict.fromkeys(urls))


def _game_icon_filename(icon_name):
    """Stable, filesystem-safe filename for a game texture identifier."""
    key = str(icon_name or "").strip()
    if not key:
        return None
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", key).strip("._-")[:72] or "game-icon"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
    return f"{safe}-{digest}.png"


def _game_icon_path(icon_name):
    filename = _game_icon_filename(icon_name)
    return GAME_ICON_CACHE_DIR / filename if filename else None


def _cached_game_icon_url(icon_name):
    path = _game_icon_path(icon_name)
    if not path or not path.is_file():
        return None
    try:
        with open(path, "rb") as handle:
            if handle.read(len(PNG_SIGNATURE)) == PNG_SIGNATURE:
                return f"/raid/icons/{path.name}"
    except OSError:
        pass
    return None


def _game_icon_urls(icon_name):
    """Use local files; suppress remote retries for recently failed icon downloads."""
    local = _cached_game_icon_url(icon_name)
    if local:
        return [local]
    if _game_icon_failure_is_in_cooldown(icon_name):
        return []
    return _game_asset_urls(icon_name)


def _cache_one_game_icon(icon_name):
    """Download one missing PNG and atomically save it to raid/icons/."""
    destination = _game_icon_path(icon_name)
    if destination is None:
        return False
    if _cached_game_icon_url(icon_name):
        return True

    urls = _game_asset_urls(icon_name)
    if not urls:
        return False
    try:
        GAME_ICON_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as ex:
        print(f"[raid hub] Cannot create game icon cache: {ex}")
        return False

    for url in urls:
        try:
            response = safe_external_get(url, timeout=(6, 20), stream=True)
            try:
                response.raise_for_status()
                content = _read_response_limited(response, 8 * 1024 * 1024)
            finally:
                response.close()
            # These game texture endpoints serve PNG files. Reject HTML/error
            # bodies even if a proxy returned HTTP 200.
            if not content.startswith(PNG_SIGNATURE):
                continue
            temp_path = destination.with_suffix(destination.suffix + f".{threading.get_ident()}.tmp")
            with open(temp_path, "wb") as handle:
                handle.write(content)
            os.replace(temp_path, destination)
            return True
        except Exception:
            continue
    return False


_STRATEGY_BASIC_ICON_RETRY_SECONDS = 10 * 60
_STRATEGY_BASIC_ICON_LAST_ATTEMPT = {}


def _ensure_strategy_basic_icon_cache():
    """Retry explicitly required Basic textures even when generic icon failures are in cooldown."""
    overrides = globals().get("STRATEGY_BASIC_ABILITY_OVERRIDES", {})
    now = time.time()
    manifest_changed = False
    for unit_name, override in overrides.items():
        icon_name = (override or {}).get("icon")
        if not icon_name or _cached_game_icon_url(icon_name):
            continue
        last_attempt = _STRATEGY_BASIC_ICON_LAST_ATTEMPT.get(icon_name, 0)
        if now - last_attempt < _STRATEGY_BASIC_ICON_RETRY_SECONDS:
            continue
        _STRATEGY_BASIC_ICON_LAST_ATTEMPT[icon_name] = now
        if _cache_one_game_icon(icon_name):
            _GAME_ICON_CACHE_FAILURES.pop(icon_name, None)
            print(f"[raid hub] Required Basic icon cached for {unit_name}: {icon_name}", flush=True)
        else:
            # This specific texture is visibly required by the Rebel guide, so
            # retry it on a shorter schedule than the general catalogue cooldown.
            _GAME_ICON_CACHE_FAILURES[icon_name] = {
                "failedAt": int(now),
                "reason": "Required Strategy Basic icon could not be cached from the verified game texture URL.",
            }
            print(f"[raid hub] Required Basic icon is not cached for {unit_name}: {icon_name}; browser fallback remains enabled.", flush=True)
        manifest_changed = True
    if manifest_changed:
        _save_game_icon_cache_manifest()


def _all_game_icon_keys(asset_data):
    """Unique icon identifiers across the entire ability and status-effect catalogues."""
    keys = set()
    for ability in asset_data.get("abilityCatalog", []) if isinstance(asset_data, dict) else []:
        if isinstance(ability, dict) and ability.get("icon"):
            keys.add(str(ability["icon"]))
    for effect in asset_data.get("effects", []) if isinstance(asset_data, dict) else []:
        if isinstance(effect, dict):
            if effect.get("icon"):
                keys.add(str(effect["icon"]))
            for alternate in effect.get("alternateIcons", []):
                if alternate:
                    keys.add(str(alternate))
    for unit in asset_data.get("units", {}).values() if isinstance(asset_data, dict) else []:
        for ability in unit.get("abilities", []) if isinstance(unit, dict) else []:
            if isinstance(ability, dict) and ability.get("icon"):
                keys.add(str(ability["icon"]))
    return sorted(keys)


def _apply_cached_icon_urls(asset_data):
    """Rewrite catalogue references to local files wherever the persistent cache exists."""
    if not isinstance(asset_data, dict):
        return asset_data
    records = list(asset_data.get("abilityCatalog", [])) + list(asset_data.get("effects", []))
    for unit in asset_data.get("units", {}).values():
        if isinstance(unit, dict):
            records.extend(unit.get("abilities", []))
    for item in records:
        if isinstance(item, dict):
            item["iconUrls"] = _game_icon_urls(item.get("icon"))
            alternates = item.get("alternateIcons", [])
            item["alternateIconUrls"] = [_game_icon_urls(icon) for icon in alternates if icon]
    keys = _all_game_icon_keys(asset_data)
    icon_files = {
        key: local_url
        for key in keys
        for local_url in [_cached_game_icon_url(key)]
        if local_url
    }
    cached = len(icon_files)
    asset_data["iconFiles"] = icon_files
    asset_data["iconCache"] = {
        "directory": "raid/icons",
        "total": len(keys),
        "cached": cached,
        "missing": len(keys) - cached,
    }
    return asset_data


def warm_game_icon_cache():
    """Warm icons once and back off persistently for assets that cannot be fetched."""
    started = time.monotonic()
    try:
        assets = build_strategy_assets()
    except Exception as ex:
        print(f"[raid hub] Game icon catalogue unavailable; will retry when Strategy opens: {ex}")
        return dict(_GAME_ICON_CACHE_STATS)

    _ensure_strategy_basic_icon_cache()
    now = time.time()
    icon_keys = _all_game_icon_keys(assets)
    # Files that exist and contain a PNG signature are always authoritative.
    # Only missing files are considered for a download attempt.
    missing = [key for key in icon_keys if not _cached_game_icon_url(key)]
    retryable = [key for key in missing if not _game_icon_failure_is_in_cooldown(key, now)]
    cooling_down = len(missing) - len(retryable)
    downloaded = 0
    failed = 0

    if retryable:
        print(f"[raid hub] Caching {len(retryable)} missing game ability/status icons...", flush=True)
        with ThreadPoolExecutor(max_workers=12) as executor:
            results = executor.map(_cache_one_game_icon, retryable)
            for completed, (key, success) in enumerate(zip(retryable, results), 1):
                if success:
                    downloaded += 1
                    _GAME_ICON_CACHE_FAILURES.pop(key, None)
                else:
                    failed += 1
                    _GAME_ICON_CACHE_FAILURES[key] = {
                        "failedAt": int(now),
                        "reason": "No valid PNG was available from the configured game asset URLs.",
                    }
                if completed % 100 == 0 or completed == len(retryable):
                    print(f"[raid hub] Icon cache: {completed}/{len(retryable)} attempted", flush=True)

    # Remove stale failure entries for icons no longer present in the catalogue,
    # and clear negative-cache entries if a file has appeared since the last run.
    active_keys = set(icon_keys)
    for key in list(_GAME_ICON_CACHE_FAILURES):
        if key not in active_keys or _cached_game_icon_url(key):
            _GAME_ICON_CACHE_FAILURES.pop(key, None)

    _save_game_icon_cache_manifest()
    _apply_cached_icon_urls(assets)
    cached_after = sum(1 for key in icon_keys if _cached_game_icon_url(key))
    still_missing = len(icon_keys) - cached_after
    stats = {
        "total": len(icon_keys),
        "cached": cached_after,
        "downloaded": downloaded,
        "missing": still_missing,
        "skipped": cooling_down,
    }
    _GAME_ICON_CACHE_STATS.update(stats)
    _strategy_assets_cache["data"] = assets
    cooldown_days = GAME_ICON_FAILURE_RETRY_SECONDS // 86400
    note = f"; {cooling_down} unavailable icon(s) skipped during their {cooldown_days}-day retry cooldown" if cooling_down else ""
    print(
        f"[raid hub] Game icon cache ready: {stats['cached']}/{stats['total']} local, "
        f"{stats['missing']} unavailable{note}, {time.monotonic() - started:.1f}s.",
        flush=True,
    )
    return stats


def _ref_id(value):
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, dict):
        for key in ("id", "skillId", "skillReference", "abilityReference", "abilityId"):
            candidate = value.get(key)
            if isinstance(candidate, str):
                return candidate
            if isinstance(candidate, (int, float)) and not isinstance(candidate, bool):
                return str(candidate)
    return None


def _localized_or_pretty(key, localization, fallback_id):
    if key and localization.get(key):
        return localization[key]
    return prettify(fallback_id or key or "Unknown")


_strategy_assets_cache = {"data": None, "built_at": 0, "failed_at": 0}
_STRATEGY_ASSETS_LOCK = threading.Lock()
STRATEGY_ASSET_CACHE_SECONDS = 21600

# Persistent game-icon cache. The browser receives local /raid/icons URLs after
# these files have been downloaded once, instead of requesting the game asset
# host every time a Strategy panel is opened.
# Persistent data lives outside the application image and is mounted at /data in Docker.
# Assets that return no usable PNG are retried monthly, not on every app restart.
GAME_ICON_FAILURE_RETRY_SECONDS = 30 * 24 * 60 * 60
_GAME_ICON_CACHE_LOCK = threading.RLock()
_GAME_ICON_CACHE_FAILURES = {}
_GAME_ICON_CACHE_STATS = {"total": 0, "cached": 0, "downloaded": 0, "missing": 0, "skipped": 0}
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _load_game_icon_cache_manifest():
    """Load persistent negative-cache entries for game assets that failed to download."""
    try:
        with GAME_ICON_CACHE_MANIFEST.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        failures = data.get("failed", {}) if isinstance(data, dict) else {}
        return {
            str(key): value
            for key, value in failures.items()
            if isinstance(key, str) and isinstance(value, dict) and value.get("failedAt")
        }
    except (OSError, ValueError, TypeError):
        return {}


def _save_game_icon_cache_manifest():
    """Atomically persist failed icon identifiers so the same 404s are not retried every run."""
    payload = {
        "version": 1,
        "updatedAt": int(time.time()),
        "retryAfterSeconds": GAME_ICON_FAILURE_RETRY_SECONDS,
        "failed": _GAME_ICON_CACHE_FAILURES,
    }
    temp_path = GAME_ICON_CACHE_MANIFEST.with_name(
        GAME_ICON_CACHE_MANIFEST.name + f".{os.getpid()}.{threading.get_ident()}.tmp"
    )
    try:
        GAME_ICON_CACHE_MANIFEST.parent.mkdir(parents=True, exist_ok=True)
        with _GAME_ICON_CACHE_LOCK:
            with temp_path.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, GAME_ICON_CACHE_MANIFEST)
    except OSError as ex:
        print(f"[raid hub] Could not save game icon retry manifest: {ex}", flush=True)
        try:
            if temp_path.exists():
                temp_path.unlink()
        except OSError:
            pass


def _game_icon_failure_is_in_cooldown(icon_name, now=None):
    """True when a missing icon recently failed and should not be requested again yet."""
    failure = _GAME_ICON_CACHE_FAILURES.get(str(icon_name or ""))
    if not isinstance(failure, dict):
        return False
    try:
        failed_at = float(failure.get("failedAt", 0))
    except (TypeError, ValueError):
        return False
    current = time.time() if now is None else now
    return failed_at > 0 and current - failed_at < GAME_ICON_FAILURE_RETRY_SECONDS


# Load the manifest at import time too, so WSGI deployments and API requests
# also suppress browser-side requests for icons known to be unavailable.
_ensure_data_directories()
_GAME_ICON_CACHE_FAILURES.update(_load_game_icon_cache_manifest())


def _valid_fleet_priority_webp(path):
    """Return True only when the file is a complete RIFF/WebP image."""
    try:
        candidate = Path(path)
        size = candidate.stat().st_size
        if size < 12 or size > FLEET_PRIORITY_BADGE_MAX_BYTES:
            return False
        with candidate.open("rb") as handle:
            header = handle.read(12)
        if len(header) != 12 or header[:4] != b"RIFF" or header[8:12] != b"WEBP":
            return False
        return int.from_bytes(header[4:8], "little") + 8 == size
    except OSError:
        return False


def _download_fleet_priority_badge(index, destination):
    """Fetch one approved badge from this project's public GitHub repository."""
    filename = f"priority-{index}.webp"
    url = f"{FLEET_PRIORITY_GITHUB_BASE}/{filename}"
    response = safe_external_get(url, timeout=(6, 20), stream=True)
    try:
        response.raise_for_status()
        content = _read_response_limited(response, FLEET_PRIORITY_BADGE_MAX_BYTES)
    finally:
        response.close()

    if len(content) < 12 or content[:4] != b"RIFF" or content[8:12] != b"WEBP":
        raise ValueError(f"GitHub did not return a valid WebP for {filename}")
    if int.from_bytes(content[4:8], "little") + 8 != len(content):
        raise ValueError(f"GitHub returned an incomplete WebP for {filename}")

    _atomic_write(destination, content)
    if not _valid_fleet_priority_webp(destination):
        raise ValueError(f"Cached badge failed validation: {filename}")


def _bootstrap_fleet_priority_badges():
    """Download missing priority badges once into persistent /data storage."""
    try:
        FLEET_PRIORITY_ASSET_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"[raid hub] Cannot create persistent Fleet Priority badge cache: {exc}", flush=True)
        return

    downloaded = 0
    available = 0
    for index in range(1, 5):
        filename = f"fleet-priority-{index}.webp"
        destination = FLEET_PRIORITY_ASSET_DIR / filename
        if _valid_fleet_priority_webp(destination):
            available += 1
            continue

        try:
            _download_fleet_priority_badge(index, destination)
            downloaded += 1
            available += 1
        except Exception as exc:
            print(
                f"[raid hub] Could not download Fleet Priority badge {filename} "
                f"from GitHub: {type(exc).__name__}: {exc}",
                flush=True,
            )

    print(
        f"[raid hub] Fleet Priority badges: {available}/4 in persistent cache "
        f"({downloaded} downloaded from GitHub).",
        flush=True,
    )


_bootstrap_fleet_priority_badges()

# Persist every successful player and raid lookup on disk. These files survive
# app restarts; the top-right Refresh control explicitly bypasses them and
# replaces the stored data with a fresh Comlink lookup.
_ACCOUNT_DATA_CACHE_LOCK = threading.RLock()
_ACCOUNT_CACHE_PRUNE_LOCK = threading.Lock()
_ACCOUNT_CACHE_LAST_PRUNE = 0.0


def _store_timed_cache(cache, key, value, max_entries=MAX_MEMORY_CACHE_ENTRIES):
    """Store a timestamped lookup result while keeping process memory bounded."""
    cache[key] = (time.time(), value)
    overflow = len(cache) - max_entries
    if overflow > 0:
        oldest = sorted(cache.items(), key=lambda item: item[1][0])[:overflow]
        for old_key, _ in oldest:
            cache.pop(old_key, None)


def _prune_account_cache(force=False):
    """Keep persistent player caches bounded by age, profile count and total disk use."""
    global _ACCOUNT_CACHE_LAST_PRUNE
    now = time.time()
    if not force and now - _ACCOUNT_CACHE_LAST_PRUNE < 600:
        return
    with _ACCOUNT_CACHE_PRUNE_LOCK:
        if not force and now - _ACCOUNT_CACHE_LAST_PRUNE < 600:
            return
        directories = []
        try:
            for directory in ACCOUNT_DATA_CACHE_DIR.iterdir():
                if directory.is_symlink() or not directory.is_dir() or not re.fullmatch(r"\d{9}", directory.name):
                    continue
                latest = directory.stat().st_mtime
                size = 0
                try:
                    for item in directory.iterdir():
                        if item.is_symlink() or not item.is_file():
                            continue
                        stat = item.stat()
                        latest = max(latest, stat.st_mtime)
                        size += stat.st_size
                except OSError:
                    pass
                directories.append((latest, size, directory))
        except OSError:
            _ACCOUNT_CACHE_LAST_PRUNE = now
            return

        retained = []
        total_bytes = 0
        for modified, size, directory in directories:
            if now - modified > ACCOUNT_CACHE_TTL:
                shutil.rmtree(directory, ignore_errors=True)
            else:
                retained.append((modified, size, directory))
                total_bytes += size

        # Keep the newest profiles, then evict the oldest until both caps are met.
        retained.sort(key=lambda item: item[0], reverse=True)
        while len(retained) > MAX_ACCOUNT_CACHE_DIRS or total_bytes > MAX_ACCOUNT_CACHE_TOTAL_BYTES:
            _, size, directory = retained.pop()
            shutil.rmtree(directory, ignore_errors=True)
            total_bytes = max(0, total_bytes - size)
        _ACCOUNT_CACHE_LAST_PRUNE = now


def _account_cache_path(kind, code, variant=None):
    if not re.fullmatch(r"\d{9}", str(code)):
        raise ValueError("Invalid ally code for account cache")
    suffix = f"_{variant}" if variant else ""
    return ACCOUNT_DATA_CACHE_DIR / str(code) / f"{kind}{suffix}.json"

def _read_account_cache(kind, code, variant=None):
    path = _account_cache_path(kind, code, variant)
    try:
        if path.is_symlink() or path.stat().st_size > MAX_ACCOUNT_CACHE_FILE_BYTES:
            return None
        with _ACCOUNT_DATA_CACHE_LOCK:
            with path.open("r", encoding="utf-8") as handle:
                saved = json.load(handle)
        if isinstance(saved, dict) and saved.get("version") == 1 and "data" in saved:
            saved_at = float(saved.get("savedAt") or 0)
            if not saved_at or time.time() - saved_at > ACCOUNT_CACHE_TTL:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
                return None
            try:
                os.utime(path.parent, None)
            except OSError:
                pass
            return saved["data"]
    except (OSError, ValueError, TypeError):
        return None
    return None

def _write_account_cache(kind, code, data, variant=None):
    path = _account_cache_path(kind, code, variant)
    payload = {"version": 1, "savedAt": int(time.time()), "data": data}
    try:
        serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(serialized) > MAX_ACCOUNT_CACHE_FILE_BYTES:
            print(f"[raid hub] Skipping oversized {kind} cache for {code}.", flush=True)
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        with _ACCOUNT_DATA_CACHE_LOCK:
            _atomic_write(path, serialized)
        _prune_account_cache()
        return True
    except (OSError, TypeError, ValueError) as error:
        print(f"[raid hub] Could not persist {kind} cache for {code}: {error}", flush=True)
        try:
            if 'temp_path' in locals() and temp_path.exists():
                temp_path.unlink()
        except OSError:
            pass
        return False



# ---------------------------------------------------------------- visitor refresh quota

_QUOTA_CLEANUP_LOCK = threading.Lock()
_QUOTA_LAST_CLEANUP = 0.0


def _quota_connection():
    global _QUOTA_LAST_CLEANUP
    _ensure_data_directories()
    connection = sqlite3.connect(str(REFRESH_QUOTA_DB), timeout=15, isolation_level=None)
    connection.execute("PRAGMA busy_timeout=15000")
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("""
        CREATE TABLE IF NOT EXISTS visitor_refresh_quota (
            visitor_hash TEXT PRIMARY KEY,
            available INTEGER NOT NULL,
            next_refill_at REAL,
            updated_at REAL NOT NULL
        )
    """)
    now = time.time()
    if now - _QUOTA_LAST_CLEANUP > 3600:
        with _QUOTA_CLEANUP_LOCK:
            if now - _QUOTA_LAST_CLEANUP > 3600:
                connection.execute("DELETE FROM visitor_refresh_quota WHERE updated_at < ?", (now - 400 * 86400,))
                connection.execute("""
                    DELETE FROM visitor_refresh_quota
                    WHERE visitor_hash IN (
                        SELECT visitor_hash FROM visitor_refresh_quota
                        ORDER BY updated_at DESC
                        LIMIT -1 OFFSET 10000
                    )
                """)
                _QUOTA_LAST_CLEANUP = now
    return connection


def _visitor_cookie_value(token):
    signature = hmac.new(COOKIE_SIGNING_SECRET_BYTES, token.encode("utf-8"), hashlib.sha256).hexdigest()
    return token + "." + signature


def _visitor_identity():
    """Use a random signed HttpOnly cookie; only its SHA-256 digest is persisted."""
    value = request.cookies.get(VISITOR_COOKIE_NAME, "")
    token = ""
    if "." in value:
        possible_token, possible_signature = value.rsplit(".", 1)
        expected = hmac.new(COOKIE_SIGNING_SECRET_BYTES, possible_token.encode("utf-8"), hashlib.sha256).hexdigest()
        if len(possible_token) >= 32 and hmac.compare_digest(possible_signature, expected):
            token = possible_token
    is_new = not bool(token)
    if is_new:
        token = secrets.token_urlsafe(32)
    visitor_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return visitor_hash, (_visitor_cookie_value(token) if is_new else None)


def _quota_payload(available, next_refill_at, now=None):
    """Expose the next refill countdown whenever the token bucket is not full."""
    current = time.time() if now is None else now
    seconds = 0
    if int(available) < REFRESH_CAPACITY and next_refill_at:
        seconds = max(0, int(float(next_refill_at) - current + 0.999))
    return {
        "available": int(available),
        "capacity": REFRESH_CAPACITY,
        "exhausted": int(available) <= 0,
        "secondsUntilNext": seconds,
    }


def _refresh_quota(visitor_hash, consume=False, return_consumed=False):
    """Atomically refill one token every five minutes and optionally spend one token."""
    now = time.time()
    connection = _quota_connection()
    consumed = False
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "INSERT OR IGNORE INTO visitor_refresh_quota(visitor_hash, available, next_refill_at, updated_at) VALUES (?, ?, NULL, ?)",
            (visitor_hash, REFRESH_CAPACITY, now),
        )
        row = connection.execute(
            "SELECT available, next_refill_at FROM visitor_refresh_quota WHERE visitor_hash = ?",
            (visitor_hash,),
        ).fetchone()
        available, next_refill_at = int(row[0]), row[1]
        if available < REFRESH_CAPACITY and next_refill_at is not None and now >= float(next_refill_at):
            gained = 1 + int((now - float(next_refill_at)) // REFRESH_REFILL_SECONDS)
            available = min(REFRESH_CAPACITY, available + gained)
            if available >= REFRESH_CAPACITY:
                next_refill_at = None
            else:
                next_refill_at = float(next_refill_at) + gained * REFRESH_REFILL_SECONDS
        # Keep the refill clock running from the first spent token, not only
        # after the bucket is completely empty. This also repairs legacy rows
        # created by the previous exhaust-first refill behaviour.
        if available >= REFRESH_CAPACITY:
            next_refill_at = None
        elif next_refill_at is None:
            next_refill_at = now + REFRESH_REFILL_SECONDS
        if consume and available > 0:
            consumed = True
            available -= 1
            if available < REFRESH_CAPACITY and next_refill_at is None:
                next_refill_at = now + REFRESH_REFILL_SECONDS
        connection.execute(
            "UPDATE visitor_refresh_quota SET available = ?, next_refill_at = ?, updated_at = ? WHERE visitor_hash = ?",
            (available, next_refill_at, now, visitor_hash),
        )
        connection.execute("COMMIT")
        payload = _quota_payload(available, next_refill_at, now)
        return (payload, consumed) if return_consumed else payload
    except Exception:
        try:
            connection.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        connection.close()


def _refund_refresh(visitor_hash):
    """Refund a token when the upstream operation fails before returning useful refreshed data."""
    now = time.time()
    connection = _quota_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT available, next_refill_at FROM visitor_refresh_quota WHERE visitor_hash = ?",
            (visitor_hash,),
        ).fetchone()
        if row:
            available = min(REFRESH_CAPACITY, int(row[0]) + 1)
            next_refill_at = None if available >= REFRESH_CAPACITY else (row[1] or now + REFRESH_REFILL_SECONDS)
            connection.execute(
                "UPDATE visitor_refresh_quota SET available = ?, next_refill_at = ?, updated_at = ? WHERE visitor_hash = ?",
                (available, next_refill_at, now, visitor_hash),
            )
        connection.execute("COMMIT")
    except Exception:
        try:
            connection.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        connection.close()


def _attach_visitor_cookie(response, cookie_value):
    if cookie_value:
        response.set_cookie(
            VISITOR_COOKIE_NAME, cookie_value, max_age=31536000,
            httponly=True, secure=COOKIE_SECURE, samesite="Lax", path="/",
        )
    response.headers["Cache-Control"] = "no-store"
    return response


def _activity_signed_cookie_value(cookie_name, token):
    message = f"{cookie_name}:{token}".encode("utf-8")
    signature = hmac.new(COOKIE_SIGNING_SECRET_BYTES, message, hashlib.sha256).hexdigest()
    return token + "." + signature


def _activity_read_signed_token(cookie_name):
    value = request.cookies.get(cookie_name, "")
    if "." not in value:
        return None
    token, signature = value.rsplit(".", 1)
    if len(token) < 32 or len(token) > 160:
        return None
    expected = hmac.new(
        COOKIE_SIGNING_SECRET_BYTES,
        f"{cookie_name}:{token}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return token if hmac.compare_digest(signature, expected) else None


def _activity_context(*, create=False):
    """Return pseudonymous visitor/session hashes; never reads or records network addresses."""
    visitor_token = _activity_read_signed_token(ACTIVITY_VISITOR_COOKIE_NAME)
    session_token = _activity_read_signed_token(ACTIVITY_SESSION_COOKIE_NAME)
    visitor_cookie = None
    session_cookie = None
    new_session = False

    if create and not visitor_token:
        visitor_token = secrets.token_urlsafe(32)
        visitor_cookie = _activity_signed_cookie_value(ACTIVITY_VISITOR_COOKIE_NAME, visitor_token)
        new_session = True
    if create and not session_token:
        session_token = secrets.token_urlsafe(32)
        session_cookie = _activity_signed_cookie_value(ACTIVITY_SESSION_COOKIE_NAME, session_token)
        new_session = True

    if not visitor_token or not session_token:
        return None

    return {
        "visitor_id": hashlib.sha256(visitor_token.encode("utf-8")).hexdigest(),
        "session_id": hashlib.sha256(session_token.encode("utf-8")).hexdigest(),
        "visitor_cookie": visitor_cookie,
        "session_cookie": session_cookie,
        "new_session": new_session,
    }


def _attach_activity_cookies(response, context):
    if context:
        if context.get("visitor_cookie"):
            response.set_cookie(
                ACTIVITY_VISITOR_COOKIE_NAME, context["visitor_cookie"],
                max_age=ACTIVITY_VISITOR_MAX_AGE, httponly=True,
                secure=COOKIE_SECURE, samesite="Lax", path="/",
            )
        if context.get("session_cookie"):
            # No Max-Age/Expires: this is a browser-session cookie.
            response.set_cookie(
                ACTIVITY_SESSION_COOKIE_NAME, context["session_cookie"],
                httponly=True, secure=COOKIE_SECURE, samesite="Lax", path="/",
            )
    response.headers["Cache-Control"] = "no-store"
    return response


def _write_activity_event(context, event, *, ally_code=None, account_name=None, result=None, role=None, selected_ship_count=None):
    """Append one allowlisted JSON event. Failure never interrupts the player's normal request."""
    if not context:
        return False
    if event not in {
        "site_entry", "account_search", "account_saved", "account_selected", "account_present",
        "raid_readiness_check", "guild_readiness_opened", "account_refresh", "fleet_priority_clicked",
    }:
        return False

    now = datetime.now(timezone.utc)
    record = {
        "schema_version": 1,
        "event_id": uuid.uuid4().hex,
        "event": event,
        "timestamp_utc": now.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "timestamp_unix": now.timestamp(),
        "visitor_id": context["visitor_id"],
        "session_id": context["session_id"],
    }
    if isinstance(ally_code, str) and re.fullmatch(r"\d{9}", ally_code):
        record["ally_code"] = ally_code
    if isinstance(account_name, str) and account_name.strip():
        record["account_name"] = account_name.strip()[:100]
    if result in {"success", "opened", "closed", "not_found", "busy", "upstream_error", "invalid_data"}:
        record["result"] = result
    if isinstance(selected_ship_count, int) and not isinstance(selected_ship_count, bool) and 0 <= selected_ship_count <= 4:
        record["selected_ship_count"] = selected_ship_count
    if role in {"main", "alt"}:
        record["role"] = role

    try:
        ACTIVITY_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        line = (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        with _ACTIVITY_WRITE_LOCK:
            flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(str(ACTIVITY_LOG_PATH), flags, 0o600)
            try:
                os.fchmod(fd, 0o600)
                os.write(fd, line)
                os.fsync(fd)
            finally:
                os.close(fd)
        return True
    except OSError as exc:
        print(f"[raid hub] Activity log write failed: {type(exc).__name__}", flush=True)
        return False


def _record_browser_activity(expected_action, event, *, ally_code=None, account_name=None, result=None, role=None):
    """Record explicit same-origin UI actions for the pseudonymous browser identity."""
    if request.headers.get("X-RaidHub-Activity") != expected_action:
        return False
    context = _activity_context(create=False)
    if not context:
        return False
    return _write_activity_event(
        context, event, ally_code=ally_code, account_name=account_name,
        result=result, role=role,
    )


def _known_account_name(code):
    """Get a previously retrieved Comlink player name without making another upstream request."""
    cached = _player_cache.get(code)
    if cached and isinstance(cached[1], dict):
        return cached[1].get("name")
    try:
        saved = _read_account_cache("player", code)
        return saved.get("name") if isinstance(saved, dict) else None
    except Exception:
        return None


def _same_origin_mutation():
    """Reject cross-site browser POSTs; Tailscale may forward the public host separately."""
    fetch_site = request.headers.get("Sec-Fetch-Site", "").lower()
    if fetch_site in ("cross-site", "same-site", "none"):
        return False
    if fetch_site == "same-origin":
        return True
    origin = request.headers.get("Origin")
    if not origin:
        return False
    parsed = urlparse(origin)
    forwarded_host = request.headers.get("X-Forwarded-Host", "").split(",", 1)[0].strip()
    expected_host = (forwarded_host or request.host).lower()
    return parsed.scheme in ("https", "http") and parsed.netloc.lower() == expected_host


def _cache_refreshed_account(code, player, raid):
    _store_timed_cache(_player_cache, code, player)
    _write_account_cache("player", code, player)
    names = RAID_NAMES
    cache_key = (code, tuple(names))
    _store_timed_cache(_raid_cache, cache_key, raid)
    variant = hashlib.sha256("\n".join(names).encode("utf-8")).hexdigest()[:16]
    _write_account_cache("raid", code, raid, variant)


STRATEGY_UNITS = (
    # Carson team core and the characters whose ability icons appear in guide/modifier text.
    ("Captain Carson Teva", "CARSONTEVA"),
    ("Rotta the Hutt", "RACCOON"),
    ("Grogu & Anzellans", "GOPHERANTS"),
    ("R5-D4", "R5D4"),
    ("Adelphi Ranger", "ADELPHIRANGER"),
    ("Stormtrooper Luke", "STORMTROOPERLUKE"),
    ("Cassian Andor (Undercover)", "CASSIANUNDERCOVER"),
    ("IG-90", "IG90"),
    ("Zuckuss", "ZUCKUSS"),
    ("The Mandalorian and Grogu", "MANDOGROGU"),
    ("Darth Jar Jar", "DARTHJARJAR"),
    # Full Sith guide: these are player units with their own ability catalogues.
    ("The Ronin", "THERONIN"),
    ("Yoda (Dark Side Vision)", "YODADSV"),
    ("Darth Vader (Duel's End)", "VADERDUELSEND"),
    ("Inquisitor Barriss", "INQUISITORBARRISS"),
    ("Major Partagaz", "MAJORPARTAGAZ"),
    ("Maul (Hate-Fueled)", "MAULHATEFUELED"),
    ("Kleya Marki", "KLEYAMARKI"),
    ("Vel Sartha", "VELSARTHA"),
    ("Cinta Kaz", "CINTAKAZ"),
    ("Starkiller (Luke Concept)", "STARKILLERLUKECONCEPT"),
    ("Zeb Orrelios (New Republic Pilot)", "ZEBORRELIOSNEWREPUBLICPILOT"),
    ("Mara Jade Skywalker", "MARAJADESKYWALKER"),
    ("Yoda & Chewie", "YODACHEWBACCA"),
    ("Colonel Ward", "COLONELWARD"),
    # Bounty Hunter guide ability icons.
    ("Asajj Ventress (Dark Disciple)", "ASAJJDARKDISCIPLE"),
    ("4-LOM", "4LOM"),
    ("Mercenary Guard Droid (B1)", "B1MERCDROID"),
    ("Jaxxon", "JAXXON"),
    # ISB strategy abilities. These four were missing from the server catalogue,
    # so their Basic/Special icons could not be resolved by the Strategy UI.
    ("Dedra Meero", "DEDRAMEERO"),
    ("KX Security Droid", "KXSECURITYDROID"),
    ("Snowtrooper Commander", "REMNANTSNOWCOMMANDER"),
    ("Stormtrooper (Concept)", "STORMTROOPERCONCEPT"),
)
STRATEGY_ISB_REQUIRED_UNITS = (
    ("Dedra Meero", "DEDRAMEERO"),
    ("KX Security Droid", "KXSECURITYDROID"),
    ("Snowtrooper Commander", "REMNANTSNOWCOMMANDER"),
    ("Stormtrooper (Concept)", "STORMTROOPERCONCEPT"),
)
STRATEGY_SITH_REQUIRED_UNITS = (
    ("Darth Jar Jar", "DARTHJARJAR"),
    ("The Ronin", "THERONIN"),
    ("Yoda (Dark Side Vision)", "YODADSV"),
    ("Darth Vader (Duel's End)", "VADERDUELSEND"),
    ("Inquisitor Barriss", "INQUISITORBARRISS"),
)
# R5-D56 is not R5-D4: it is The Ronin's summoned PVE companion.
STRATEGY_SUMMON_UNITS = (("R5-D56", "PVE_R5D56"),)
STRATEGY_REQUIRED_UNITS = STRATEGY_UNITS[:5] + STRATEGY_ISB_REQUIRED_UNITS + STRATEGY_SITH_REQUIRED_UNITS
# Verified from Comlink's units.basicAttackRef -> ability.id relationship and
# SWGOH.GG's Clem ability record. This fallback guarantees the guide can show
# Cassian's Basic icon even if a unit variant omits the direct reference row.
STRATEGY_BASIC_ABILITY_OVERRIDES = {
    "Cassian Andor (Undercover)": {
        "id": "basicability_cassianundercover",
        "name": "Clem",
        "icon": "tex.ability_cassianundercover_basic",
    },
}
STRATEGY_EFFECT_TYPE_OVERRIDES = {
    "ontherun": "debuff",
    "bleed": "debuff",
    "expose": "debuff",
}
STRATEGY_EFFECT_TYPE_FORCE_OVERRIDES = {
    "manipulated": "neutral",
    "darkmasterstraining": "debuff",
}


def _strategy_effect_type(row, display_name):
    """Preserve game metadata except for explicitly verified guide-specific classifications."""
    normalized_name = re.sub(r"[^a-z0-9]+", "", str(display_name or "").lower())
    forced_type = STRATEGY_EFFECT_TYPE_FORCE_OVERRIDES.get(normalized_name)
    if forced_type:
        return forced_type
    if isinstance(row, dict):
        for key in ("statusType", "effectType", "effectCategory", "category", "type"):
            value = row.get(key)
            if isinstance(value, str):
                normalized = value.strip().lower()
                if any(token in normalized for token in ("debuff", "negative", "harmful")):
                    return "debuff"
                if any(token in normalized for token in ("buff", "positive", "beneficial")):
                    return "buff"
        if row.get("isDebuff") is True:
            return "debuff"
        if row.get("isBuff") is True:
            return "buff"
    return STRATEGY_EFFECT_TYPE_OVERRIDES.get(normalized_name, "")


def build_strategy_assets():
    """Return API-derived ability and status-effect icon catalogues for Strategy guides and modifiers."""
    now = time.time()
    if _strategy_assets_cache["data"] and now - _strategy_assets_cache["built_at"] < STRATEGY_ASSET_CACHE_SECONDS:
        return _strategy_assets_cache["data"]
    if now - _strategy_assets_cache["failed_at"] < 60:
        return _strategy_assets_cache.get("data") or {"units": {}, "effects": [], "effectIconPriority": [], "warnings": ["Game data is temporarily unavailable."]}

    warnings = []
    skills = get_skill_catalog()
    if not skills:
        warnings.append("Skill definitions could not be loaded.")

    try:
        ability_rows = _download_gamedata_json([GAMEDATA_ABILITIES, GAMEDATA_ABILITIES + ".br"], "ability")
    except Exception as ex:
        ability_rows = []
        warnings.append(f"Ability definitions unavailable: {ex}")
    ability_by_id = {str(row.get("id")): row for row in ability_rows if isinstance(row, dict) and row.get("id")}

    try:
        effect_rows = _download_gamedata_json([GAMEDATA_EFFECTS, GAMEDATA_EFFECTS[:-3]], "effect", compressed=True)
    except Exception as ex:
        effect_rows = []
        warnings.append(f"Status-effect definitions unavailable: {ex}")

    try:
        priority_rows = _download_gamedata_json([GAMEDATA_EFFECT_PRIORITY], "effectIconPriority")
        if priority_rows and isinstance(priority_rows[0], dict):
            priority_rows = [row.get("persistentIcon") or row.get("id") for row in priority_rows if isinstance(row, dict)]
    except Exception as ex:
        priority_rows = []
        warnings.append(f"Effect icon priority list unavailable: {ex}")

    try:
        localization = get_localization()
    except Exception as ex:
        localization = {}
        warnings.append(f"English game localization unavailable: {ex}")

    unit_table = get_unit_table() or {}
    pve_unit_table = get_pve_unit_table() or {}
    try:
        name_index = unit_name_index()
    except Exception:
        name_index = {}

    units = {}
    for display_name, fallback_base in STRATEGY_UNITS:
        matched = name_index.get(norm_name(display_name)) or []
        base_id = next((base for base in matched if base in unit_table), None) or (matched[0] if matched else fallback_base)
        unit_def = unit_table.get(base_id) or unit_table.get(fallback_base) or {}
        refs = list(unit_def.get("skillRefs") or [])
        direct_refs = unit_def.get("directAbilityRefs") or {}
        if isinstance(direct_refs, dict):
            direct_ref_items = list(direct_refs.items())
        else:
            # Backward compatibility for any previously cached legacy unit table.
            direct_ref_items = [("", ref) for ref in direct_refs]
        abilities = []
        seen_ability_ids = set()

        for ref in refs:
            skill_id = _ref_id(ref)
            skill = skills.get(skill_id, {}) if skill_id else (ref if isinstance(ref, dict) else {})
            ability_id = skill.get("abilityReference") or skill.get("abilityRef") or skill.get("abilityId")
            if not ability_id and isinstance(ref, dict):
                ability_id = ref.get("abilityReference") or ref.get("abilityRef") or ref.get("abilityId")
            ability = ability_by_id.get(str(ability_id), {}) if ability_id else {}
            if not ability:
                continue
            ability_id = str(ability.get("id") or ability_id)
            if ability_id in seen_ability_ids:
                continue
            seen_ability_ids.add(ability_id)
            name_key = ability.get("nameKey") or skill.get("nameKey")
            icon_key = ability.get("icon") or ability.get("iconName")
            abilities.append({
                "id": ability_id,
                "name": _localized_or_pretty(name_key, localization, ability_id),
                "nameKey": name_key,
                "skillId": skill.get("id") or skill_id,
                "skillType": skill.get("skillType"),
                "icon": icon_key,
                "iconUrls": _game_asset_urls(icon_key),
            })

        # Unit definitions also carry direct refs for basic/leader/unique abilities.
        # Comlink's units.basicAttackRef points straight to ability.id; it is not
        # represented by a skill row, so it must be tagged as Basic here.
        for ref_name, ability_id in direct_ref_items:
            ability = ability_by_id.get(str(ability_id), {})
            if not ability:
                continue
            direct_skill_type = "basic" if ref_name == "basicAttackRef" else None
            if str(ability_id) in seen_ability_ids:
                if direct_skill_type:
                    existing = next((item for item in abilities if item.get("id") == str(ability_id)), None)
                    if existing:
                        existing["skillType"] = direct_skill_type
                        existing["skillTypes"] = sorted(set(existing.get("skillTypes") or []) | {direct_skill_type})
                continue
            seen_ability_ids.add(str(ability_id))
            name_key = ability.get("nameKey")
            icon_key = ability.get("icon") or ability.get("iconName")
            abilities.append({
                "id": str(ability_id),
                "name": _localized_or_pretty(name_key, localization, ability_id),
                "nameKey": name_key,
                "skillId": None,
                "skillType": direct_skill_type,
                "skillTypes": [direct_skill_type] if direct_skill_type else [],
                "icon": icon_key,
                "iconUrls": _game_asset_urls(icon_key),
            })
        # Comlink exposes Basic as a direct units.basicAttackRef -> ability.id
        # link, not as a skillType row. Cassian's Basic (Clem) is also pinned by
        # its verified game-data ability ID as a fallback, so the guide never
        # relies on guessing a skillType that Comlink does not provide.
        basic_override = STRATEGY_BASIC_ABILITY_OVERRIDES.get(display_name)
        if basic_override:
            basic_ref = _ref_id(direct_refs.get("basicAttackRef")) if isinstance(direct_refs, dict) else None
            basic_id = basic_ref or basic_override["id"]
            basic_record = ability_by_id.get(str(basic_id)) or ability_by_id.get(basic_override["id"]) or {}
            basic_icon = basic_record.get("icon") or basic_record.get("iconName") or basic_override["icon"]
            basic_name_key = basic_record.get("nameKey")
            basic_name = _localized_or_pretty(basic_name_key, localization, basic_override["name"]) if basic_name_key else basic_override["name"]
            basic_item = next((item for item in abilities if str(item.get("id")) == str(basic_id)), None)
            if basic_item is None:
                basic_item = next((item for item in abilities if str(item.get("id")) == basic_override["id"]), None)
            if basic_item is None:
                basic_item = {
                    "id": str(basic_id),
                    "name": basic_name,
                    "nameKey": basic_name_key,
                    "skillId": None,
                    "skillType": "basic",
                    "skillTypes": ["basic"],
                    "icon": basic_icon,
                    "iconUrls": _game_asset_urls(basic_icon),
                }
                abilities.append(basic_item)
            else:
                basic_item.update({
                    "name": basic_name,
                    "skillType": "basic",
                    "skillTypes": sorted(set(basic_item.get("skillTypes") or []) | {"basic"}),
                    "icon": basic_icon,
                })
                basic_item.setdefault("iconUrls", _game_asset_urls(basic_icon))

        units[display_name] = {"baseId": base_id, "abilities": abilities}

    # Summoned units are deliberately loaded from units_pve.json, not units.json.
    # R5-D56 has no roster-owned unit entry and must never be resolved as R5-D4.
    for display_name, summon_definition_id in STRATEGY_SUMMON_UNITS:
        unit_def = pve_unit_table.get(summon_definition_id) or {}
        if not unit_def:
            warnings.append(f"{display_name} summon definition {summon_definition_id} was not found in units_pve.")
        refs = list(unit_def.get("skillRefs") or [])
        direct_refs = unit_def.get("directAbilityRefs") or {}
        abilities = []
        seen_ability_ids = set()

        for ref in refs:
            skill_id = _ref_id(ref)
            skill = skills.get(skill_id, {}) if skill_id else (ref if isinstance(ref, dict) else {})
            ability_id = skill.get("abilityReference") or skill.get("abilityRef") or skill.get("abilityId")
            if not ability_id and isinstance(ref, dict):
                ability_id = ref.get("abilityReference") or ref.get("abilityRef") or ref.get("abilityId")
            ability = ability_by_id.get(str(ability_id), {}) if ability_id else {}
            if not ability:
                continue
            ability_id = str(ability.get("id") or ability_id)
            if ability_id in seen_ability_ids:
                continue
            seen_ability_ids.add(ability_id)
            name_key = ability.get("nameKey") or skill.get("nameKey")
            icon_key = ability.get("icon") or ability.get("iconName")
            abilities.append({
                "id": ability_id,
                "name": _localized_or_pretty(name_key, localization, ability_id),
                "nameKey": name_key,
                "skillId": skill.get("id") or skill_id,
                "skillType": skill.get("skillType"),
                "icon": icon_key,
                "iconUrls": _game_asset_urls(icon_key),
            })

        if isinstance(direct_refs, dict):
            direct_ref_items = list(direct_refs.items())
        else:
            direct_ref_items = [("", ref) for ref in direct_refs]
        for ref_name, ability_id in direct_ref_items:
            ability = ability_by_id.get(str(ability_id), {})
            if not ability or str(ability_id) in seen_ability_ids:
                continue
            seen_ability_ids.add(str(ability_id))
            name_key = ability.get("nameKey")
            icon_key = ability.get("icon") or ability.get("iconName")
            skill_type = "basic" if ref_name == "basicAttackRef" else None
            abilities.append({
                "id": str(ability_id),
                "name": _localized_or_pretty(name_key, localization, ability_id),
                "nameKey": name_key,
                "skillId": None,
                "skillType": skill_type,
                "skillTypes": [skill_type] if skill_type else [],
                "icon": icon_key,
                "iconUrls": _game_asset_urls(icon_key),
            })
        units[display_name] = {"baseId": summon_definition_id, "abilities": abilities}
        if not abilities:
            warnings.append(f"{display_name} was found but no ability references could be resolved.")
        elif not any(str(item.get("name", "")).casefold() == "arc jab" for item in abilities):
            warnings.append(f"{display_name} ability catalogue is missing Arc Jab (Basic).")
        elif not any(str(item.get("name", "")).casefold() == "guided payload" for item in abilities):
            warnings.append(f"{display_name} ability catalogue is missing Guided Payload (Special).")

    ability_skill_types = {}
    for skill in skills.values():
        if not isinstance(skill, dict):
            continue
        ability_ref = skill.get("abilityReference") or skill.get("abilityRef") or skill.get("abilityId")
        skill_type = skill.get("skillType")
        if ability_ref and skill_type:
            ability_skill_types.setdefault(str(ability_ref), set()).add(str(skill_type))

    ability_catalog = []
    seen_catalog_abilities = set()
    for row in ability_rows:
        if not isinstance(row, dict):
            continue
        ability_id = str(row.get("id") or "")
        icon_key = row.get("icon") or row.get("iconName")
        if not ability_id or not icon_key or ability_id in seen_catalog_abilities:
            continue
        seen_catalog_abilities.add(ability_id)
        name_key = row.get("nameKey")
        ability_catalog.append({
            "id": ability_id,
            "name": _localized_or_pretty(name_key, localization, ability_id),
            "nameKey": name_key,
            "skillTypes": sorted(ability_skill_types.get(ability_id, set())),
            "icon": str(icon_key),
            "iconUrls": _game_icon_urls(icon_key),
        })

    effects = []
    seen_effect_icons = set()
    for row in effect_rows:
        if not isinstance(row, dict):
            continue
        icon_key = row.get("persistentIcon") or row.get("icon")
        if not icon_key:
            continue
        icon_key = str(icon_key)
        dedupe_key = (str(row.get("id") or ""), icon_key)
        if dedupe_key in seen_effect_icons:
            continue
        seen_effect_icons.add(dedupe_key)
        name_key = row.get("nameKey") or row.get("descKey")
        effect_id = str(row.get("id") or icon_key)
        effect_name = _localized_or_pretty(name_key, localization, effect_id)
        alternate_icons = []
        for alternate in (row.get("persistentIcon"), row.get("icon")):
            if alternate and str(alternate) != icon_key and str(alternate) not in alternate_icons:
                alternate_icons.append(str(alternate))
        effects.append({
            "id": effect_id,
            "name": effect_name,
            "nameKey": name_key,
            "icon": icon_key,
            "alternateIcons": alternate_icons,
            "iconUrls": _game_icon_urls(icon_key),
            "statusType": _strategy_effect_type(row, effect_name),
        })

    result = {
        "units": units,
        "abilityCatalog": ability_catalog,
        "effects": effects,
        "effectIconPriority": [str(value) for value in priority_rows if value],
        "warnings": warnings,
    }
    # Keep complete catalogues for six hours, but never let a transient partial
    # download (for example a failed effect.json.br request) poison that cache.
    complete_catalogue = bool(ability_rows and effect_rows and all(
        units.get(name, {}).get("abilities") for name, _ in STRATEGY_REQUIRED_UNITS
    ) and all(units.get(name, {}).get("abilities") for name, _ in STRATEGY_SUMMON_UNITS))
    if complete_catalogue:
        _strategy_assets_cache.update({"data": result, "built_at": now, "failed_at": 0})
    else:
        _strategy_assets_cache.update({"data": result, "built_at": now - STRATEGY_ASSET_CACHE_SECONDS, "failed_at": now})
    return result


def build_raid_from_raw(raw, names, *, include_assets=True, include_zeta=True):
    """Build the canonical raid-unit map from an already-fetched Comlink player response."""
    ztable = get_zeta_table() if include_zeta else None
    utable = get_unit_table() or {}
    roster = {}
    for unit in raw.get("rosterUnit") or []:
        base = str(unit.get("definitionId", "")).split(":")[0]
        rel = (unit.get("relic") or {}).get("currentTier") or 0
        roster[base] = {
            "stars": unit.get("currentRarity") or 0,
            "level": unit.get("currentLevel") or 0,
            "gear": unit.get("currentTier") or 0,
            "relic": rel - 2 if rel >= 2 else 0,  # Comlink: relic tier 2 = R0, 3 = R1 ...
            "zetas": count_zetas(unit, ztable) if ztable else {"have": 0, "total": 0},
        }
    index = unit_name_index()
    units, unmatched = {}, []
    for name in names:
        key = norm_name(name)
        ids = index.get(key)
        if not ids:
            close = difflib.get_close_matches(key, list(index), n=1, cutoff=0.88)
            ids = index.get(close[0]) if close else None
        if not ids:
            unmatched.append(name)
            units[name] = {"name": name, "owned": False, "stars": 0, "level": 0, "gear": 0, "relic": 0, "icons": [], "zetas": {"have": 0, "total": 0}}
            continue
        # Several IDs can share a name: prefer an owned unit, then a canonical player unit.
        base = next((unit_id for unit_id in ids if unit_id in roster), None) or next((unit_id for unit_id in ids if unit_id in utable), ids[0])
        owned = roster.get(base)
        unit_meta = utable.get(base, {})
        units[name] = {
            "name": name, "baseId": base, "owned": owned is not None,
            "stars": owned["stars"] if owned else 0,
            "level": owned["level"] if owned else 0,
            "gear": owned["gear"] if owned else 0,
            "relic": owned["relic"] if owned else 0,
            "icons": unit_urls(base, unit_meta.get("thumb")) if include_assets else [],
            "zetas": owned["zetas"] if owned else {"have": 0, "total": 0},
            "side": unit_meta.get("side"),
        }
    return {"units": units, "unmatched": unmatched, "zetaData": ztable is not None}


def build_raid(code, names):
    return build_raid_from_raw(get_player_raw(code), names, include_assets=True, include_zeta=True)


# ---------------------------------------------------------------- restricted guild readiness
_GUILD_ROSTER_LOCK = threading.Lock()


def _b64url(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _guild_roster_token(guild_id, member_ids):
    payload = {
        "guild_id": str(guild_id),
        "member_ids": [str(value) for value in member_ids],
        "exp": int(time.time()) + GUILD_TOKEN_TTL,
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    encoded = _b64url(raw)
    signature = hmac.new(COOKIE_SIGNING_SECRET_BYTES, encoded.encode("ascii"), hashlib.sha256).digest()
    return encoded + "." + _b64url(signature)


def _verify_guild_roster_token(token):
    if not isinstance(token, str) or len(token) > 16000 or token.count(".") != 1:
        return None
    encoded, signature = token.split(".", 1)
    expected = _b64url(hmac.new(COOKIE_SIGNING_SECRET_BYTES, encoded.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        payload = json.loads(raw)
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or int(payload.get("exp") or 0) < int(time.time()):
        return None
    guild_id = str(payload.get("guild_id") or "")
    member_ids = payload.get("member_ids")
    if not guild_id or not isinstance(member_ids, list) or not 1 <= len(member_ids) <= 50:
        return None
    if any(not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", value) for value in member_ids):
        return None
    return {"guild_id": guild_id, "member_ids": member_ids, "exp": int(payload["exp"])}


def _player_id(raw):
    value = raw.get("playerId") if isinstance(raw, dict) else None
    return str(value) if value is not None else ""


def _guild_member_rows(guild):
    """Normalize Comlink's compact member-ID list and detailed member objects."""
    rows = guild.get("member") if isinstance(guild, dict) else None
    if not isinstance(rows, list):
        rows = guild.get("members") if isinstance(guild, dict) else None
    normalized = []
    if not isinstance(rows, list):
        return normalized
    for row in rows:
        if isinstance(row, dict):
            normalized.append(row)
        elif isinstance(row, (str, int)):
            player_id = str(row)
            if player_id:
                normalized.append({"playerId": player_id})
    return normalized


def _guild_payload(response):
    if not isinstance(response, dict):
        return {}
    nested = response.get("guild")
    return nested if isinstance(nested, dict) else response


def _guild_roster_cache_path(guild_id, player_id):
    digest = hashlib.sha256((str(guild_id) + ":" + str(player_id)).encode("utf-8")).hexdigest()
    return GUILD_MEMBER_CACHE_DIR / (digest + ".json")


def _read_guild_roster_cache(guild_id, player_id):
    path = _guild_roster_cache_path(guild_id, player_id)
    try:
        if time.time() - path.stat().st_mtime > GUILD_ROSTER_CACHE_TTL:
            return None
        if path.stat().st_size > 12 * 1024 * 1024:
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
        # Version 2 adds portrait candidates to every raid unit for the Guild
        # Readiness member-team panel. Old compact caches must be rebuilt once.
        if value.get("version") == 2 and value.get("guild_id") == str(guild_id) and isinstance(value.get("payload"), dict):
            return value["payload"]
    except (OSError, ValueError, AttributeError):
        return None
    return None


def _write_guild_roster_cache(guild_id, player_id, payload):
    GUILD_MEMBER_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = _guild_roster_cache_path(guild_id, player_id)
    content = json.dumps({"version": 2, "guild_id": str(guild_id), "payload": payload}, separators=(",", ":")).encode("utf-8")
    if len(content) <= 12 * 1024 * 1024:
        _atomic_write(path, content)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


# ---------------------------------------------------------------- routes and response hardening
@app.after_request
def add_security_headers(response):
    nonce = getattr(g, "csp_nonce", None)
    script_source = f"'self' 'nonce-{nonce}'" if nonce else "'self'"
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), usb=()")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        f"script-src {script_source}; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "img-src 'self' https://game-assets.swgoh.gg https://swgoh.gg data: blob:; "
        "font-src 'self' https://fonts.gstatic.com data:; "
        "connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; upgrade-insecure-requests",
    )
    if COOKIE_SECURE:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if request.path.startswith("/api/") or request.path in ("/", "/maintenance-status"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.before_request
def block_api_during_maintenance():
    """Prevent active clients from continuing to use API endpoints during maintenance."""
    if maintenance_mode_enabled() and request.path.startswith("/api/"):
        return jsonify(error="Raid Hub is temporarily unavailable while maintenance is in progress."), 503


@app.route("/healthz")
def healthz():
    # Keep the container health check available so orchestration does not restart the app.
    return "ok", 200, {"Cache-Control": "no-store"}


@app.route("/maintenance-status")
def maintenance_status():
    # The maintenance page polls this endpoint to detect when the site is back.
    # The normal application deliberately does not poll, so entering maintenance
    # never forces active visitors to refresh into the maintenance screen.
    return jsonify(maintenance=maintenance_mode_enabled()), 200, {"Cache-Control": "no-store"}


@app.route("/")
def index():
    nonce = secrets.token_urlsafe(24)
    g.csp_nonce = nonce
    page_name = "maintenance.html" if maintenance_mode_enabled() else "index.html"
    html = (PROJECT_DIR / page_name).read_text(encoding="utf-8")
    html, count = re.subn(r"<script(\s|>)", lambda match: f'<script nonce="{nonce}"' + match.group(1), html, count=1, flags=re.I)
    if count != 1:
        return "Application entry point is not configured correctly.", 500
    return make_response(html)


@app.route("/leagues/<name>")
def league_file(name):
    if not re.fullmatch(r"[a-z]+\.png", name):
        return "Not found", 404
    return send_from_directory(str(LEAGUE_ASSETS_DIR), name, max_age=86400)


@app.route("/fleet/priority/<name>")
def fleet_priority_badge_file(name):
    if name not in {f"priority-{index}.webp" for index in range(1, 5)}:
        return "Not found", 404
    cached_name = name.replace("priority-", "fleet-priority-", 1)
    if not _valid_fleet_priority_webp(GAME_ICON_CACHE_DIR / cached_name):
        return "Not found", 404
    return send_from_directory(str(GAME_ICON_CACHE_DIR), cached_name, max_age=31536000)


@app.route("/raid/icons/<name>")
def game_icon_file(name):
    is_png = bool(re.fullmatch(r"[A-Za-z0-9._-]{1,100}\.png", name))
    is_fleet_badge = bool(re.fullmatch(r"fleet-priority-[1-4]\.webp", name))
    if (not is_png and not is_fleet_badge) or name.startswith("."):
        return "Not found", 404
    return send_from_directory(str(GAME_ICON_CACHE_DIR), name, max_age=31536000 if is_fleet_badge else 86400)


@app.route("/raid/<path:name>")
def raid_file(name):
    # Explicit public allowlist: the cache manifest, account data and other private files are never served.
    if name in {"icon_lg.png", "icon_sm.png", "tier_badge.png"}:
        return send_from_directory(str(RAID_ASSETS_DIR), name, max_age=86400)
    match = re.fullmatch(r"(frames|targets)/([A-Za-z0-9._-]+\.png)", name)
    if match:
        return send_from_directory(str(RAID_ASSETS_DIR / match.group(1)), match.group(2), max_age=86400)
    if name == "strategy/important_modifiers.json":
        return send_from_directory(str(RAID_ASSETS_DIR / "strategy"), "important_modifiers.json", max_age=300)
    # Only the seven explicitly named crate images are public; the rest of /data/assets stays private.
    if re.fullmatch(r"crates/crate_[1-7]\.png", name):
        return send_from_directory(str(RAID_ASSETS_DIR / "crates"), name.rsplit("/", 1)[-1], max_age=86400)
    return "Not found", 404


@app.route("/api/activity/session", methods=["POST"])
def api_activity_session():
    """Create or resume a pseudonymous browser/session identity and record a new site entry."""
    if not _same_origin_mutation():
        return jsonify(error="Request rejected."), 403
    context = _activity_context(create=True)
    new_session = bool(context and context.get("new_session"))
    response = make_response(jsonify({"enabled": bool(context), "new_session": new_session}))
    if new_session:
        _write_activity_event(context, "site_entry")
    response.delete_cookie(
        "__Host-raid_hub_activity_consent", path="/", secure=COOKIE_SECURE,
        httponly=False, samesite="Lax",
    )
    return _attach_activity_cookies(response, context)


@app.route("/api/activity/fleet-priority", methods=["POST"])
def api_activity_fleet_priority():
    """Record each deliberate click on the Fleet Priority panel toggle."""
    if not _same_origin_mutation():
        return jsonify(error="Request rejected."), 403
    if request.headers.get("X-RaidHub-Activity") != "fleet-priority-click":
        return jsonify(error="Request rejected."), 403
    context = _activity_context(create=False)
    if not context:
        return jsonify({"recorded": False}), 200, {"Cache-Control": "no-store"}
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Invalid Fleet Priority activity."), 400
    state = body.get("state")
    count = body.get("selected_ship_count", 0)
    if state not in {"opened", "closed"} or not isinstance(count, int) or isinstance(count, bool) or not 0 <= count <= 4:
        return jsonify(error="Invalid Fleet Priority activity."), 400
    recorded = _write_activity_event(
        context, "fleet_priority_clicked", result=state, selected_ship_count=count,
    )
    return jsonify({"recorded": bool(recorded)}), 200, {"Cache-Control": "no-store"}


@app.route("/api/activity/account", methods=["POST"])
def api_activity_account():
    """Record Main/Alt account use or a full Guild Readiness panel open."""
    if not _same_origin_mutation():
        return jsonify(error="Request rejected."), 403
    if request.headers.get("X-RaidHub-Activity") != "account-use":
        return jsonify(error="Request rejected."), 403
    context = _activity_context(create=False)
    if not context:
        return jsonify({"recorded": False}), 200, {"Cache-Control": "no-store"}
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Invalid account activity."), 400
    code = body.get("ally_code")
    role = body.get("role")
    action = body.get("action")
    action_events = {
        "saved": ("account_saved", "success"),
        "selected": ("account_selected", "success"),
        "present": ("account_present", "success"),
        "guild_readiness_opened": ("guild_readiness_opened", "opened"),
    }
    if not isinstance(code, str) or not re.fullmatch(r"\d{9}", code) or role not in {"main", "alt"} or action not in action_events:
        return jsonify(error="Invalid account activity."), 400
    # A browser may already have this Main/Alt account saved even after the
    # server-side player cache expires. Preserve the observed Ally Code link;
    # a later Comlink response can add or update the display name.
    account_name = _known_account_name(code)
    event, result = action_events[action]
    _write_activity_event(context, event, ally_code=code, account_name=account_name, role=role, result=result)
    return jsonify({"recorded": True}), 200, {"Cache-Control": "no-store"}


@app.route("/api/raid/<code>")
def api_raid(code):
    if not re.fullmatch(r"\d{9}", code):
        return jsonify(error="Ally code must be 9 digits."), 400

    def record(outcome, profile=None):
        _record_browser_activity(
            "readiness-check", "raid_readiness_check", ally_code=code,
            account_name=(profile.get("name") if isinstance(profile, dict) else _known_account_name(code)),
            result=outcome, role=request.headers.get("X-RaidHub-Account-Role"),
        )

    supplied_names = request.args.getlist("n")
    if supplied_names and tuple(supplied_names) != RAID_NAMES:
        return jsonify(error="Invalid raid roster request."), 400
    names = RAID_NAMES
    cache_key = (code, tuple(names))
    hit = _raid_cache.get(cache_key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        record("success")
        return jsonify(hit[1])
    variant = hashlib.sha256("\n".join(names).encode("utf-8")).hexdigest()[:16]
    saved = _read_account_cache("raid", code, variant)
    if saved is not None:
        _store_timed_cache(_raid_cache, cache_key, saved)
        record("success")
        return jsonify(saved)
    if not LOOKUP_SLOTS.acquire(timeout=0.25):
        record("busy")
        return jsonify(error="The server is busy. Please try again shortly."), 503, {"Retry-After": "5"}
    try:
        try:
            result = build_raid(code, names)
        except requests.exceptions.ConnectionError:
            record("upstream_error")
            return jsonify(error="The game data service is temporarily unavailable."), 502
        except Exception as e:
            record("upstream_error")
            print(f"[raid hub] Raid lookup failed: {type(e).__name__}: {e}", flush=True)
            return jsonify(error="Raid lookup failed. Please try again later."), 502
    finally:
        LOOKUP_SLOTS.release()
    _store_timed_cache(_raid_cache, cache_key, result)
    _write_account_cache("raid", code, result, variant)
    record("success")
    return jsonify(result)


@app.route("/api/guild/lookup", methods=["POST"])
def api_guild_lookup():
    """Allow guild scoring only when both configured owner Ally Codes belong to that guild."""
    if not _same_origin_mutation():
        return jsonify(error="Request rejected."), 403
    body = request.get_json(silent=True)
    code = body.get("ally_code") if isinstance(body, dict) else None
    force_refresh = isinstance(body, dict) and body.get("refresh") is True
    if not isinstance(code, str) or not re.fullmatch(r"\d{9}", code):
        return jsonify(error="Select a valid saved Ally Code first."), 400

    visitor_hash = cookie_value = None
    quota_consumed = False
    if force_refresh:
        visitor_hash, cookie_value = _visitor_identity()
        try:
            quota, quota_consumed = _refresh_quota(visitor_hash, consume=True, return_consumed=True)
        except Exception as exc:
            print(f"[raid hub] Guild refresh quota storage failed: {type(exc).__name__}: {exc}", flush=True)
            response = make_response(jsonify(error="Refresh availability is temporarily unavailable."), 503)
            return _attach_visitor_cookie(response, cookie_value)
        if not quota_consumed:
            response = make_response(jsonify(
                error="All refreshes have been used. Wait for the next refresh token.", quota=quota
            ), 429)
            response.headers["Retry-After"] = str(max(1, quota["secondsUntilNext"]))
            return _attach_visitor_cookie(response, cookie_value)

    def finish(payload, status=200, *, refund=False, retry_after=None):
        """Attach the shared quota to manual-refresh responses and refund failed lookups."""
        if force_refresh:
            if refund and quota_consumed:
                try:
                    _refund_refresh(visitor_hash)
                except Exception as exc:
                    print(f"[raid hub] Guild refresh quota refund failed: {type(exc).__name__}: {exc}", flush=True)
            try:
                payload["quota"] = _refresh_quota(visitor_hash)
            except Exception as exc:
                print(f"[raid hub] Guild refresh quota update failed: {type(exc).__name__}: {exc}", flush=True)
            response = make_response(jsonify(payload), status)
            if retry_after is not None:
                response.headers["Retry-After"] = str(retry_after)
            return _attach_visitor_cookie(response, cookie_value)
        response = make_response(jsonify(payload), status)
        response.headers["Cache-Control"] = "no-store"
        if retry_after is not None:
            response.headers["Retry-After"] = str(retry_after)
        return response

    if not LOOKUP_SLOTS.acquire(timeout=8):
        return finish({"error": "The server is busy. Please try again shortly."}, 503, refund=True, retry_after=5)
    try:
        profiles = {}
        for allowed_code in AUTHORIZED_GUILD_CODES:
            profiles[allowed_code] = get_player_raw(allowed_code)
        guild_ids = [str(profiles[c].get("guildId") or "") for c in AUTHORIZED_GUILD_CODES]
        if not guild_ids[0] or guild_ids[0] != guild_ids[1]:
            return finish({"error": "The two authorized profiles are no longer in the same guild. Guild readiness is unavailable."}, 403, refund=True)
        authorized_guild_id = guild_ids[0]
        # Resolve the current authorized guild name once so the foreign-guild
        # message remains accurate even if Comlink omits guildName on /player.
        guild = _guild_payload(get_guild_raw(authorized_guild_id))
        guild_profile = guild.get("profile") if isinstance(guild.get("profile"), dict) else {}
        auth_name = str(
            guild_profile.get("name")
            or profiles[AUTHORIZED_GUILD_CODES[0]].get("guildName")
            or profiles[AUTHORIZED_GUILD_CODES[1]].get("guildName")
            or "the authorized guild"
        )
        selected = profiles.get(code)
        if selected is None:
            selected = get_player_raw(code)
        if str(selected.get("guildId") or "") != authorized_guild_id:
            return finish({"error": f"Foreign guild lookups are disabled. You can only look up the score for {auth_name}."}, 403, refund=True)

        members = _guild_member_rows(guild)
        member_ids = []
        member_lookup = {}
        for row in members:
            pid = str(row.get("playerId") or "")
            if not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", pid):
                continue
            if pid not in member_lookup:
                member_ids.append(pid)
                member_lookup[pid] = row
        authorized_ids = [_player_id(profiles[c]) for c in AUTHORIZED_GUILD_CODES]
        selected_id = _player_id(selected)
        if not all(pid and pid in member_lookup for pid in authorized_ids) or not selected_id or selected_id not in member_lookup:
            return finish({"error": "Guild membership could not be verified. Please try again later."}, 403, refund=True)
        if not 1 <= len(member_ids) <= 50:
            return finish({"error": "The guild member list was incomplete or invalid."}, 502, refund=True)

        if force_refresh:
            # A user-requested refresh must bypass the 20-minute member-roster cache.
            for player_id in member_ids:
                try:
                    _guild_roster_cache_path(authorized_guild_id, player_id).unlink(missing_ok=True)
                except OSError as exc:
                    raise RuntimeError("The cached guild rosters could not be cleared for refresh.") from exc

        guild_name = str(guild_profile.get("name") or auth_name or selected.get("guildName") or "Guild")
        # The emblem is taken from the two fixed, authorized Ally Codes, then
        # resolved through Comlink's guildBanner game-data mapping. Do not use
        # a generic SVG/checkmark as a substitute.
        guild_emblem = guild_emblem_info(
            [profiles[AUTHORIZED_GUILD_CODES[0]], profiles[AUTHORIZED_GUILD_CODES[1]]],
            guild_profile,
        )
        member_rows = []
        for pid in member_ids:
            row = member_lookup[pid]
            member_portrait_id = row.get("playerPortrait")
            member_icon_name = portrait_icon_name(member_portrait_id) if member_portrait_id else None
            member_icon_urls = texture_urls(member_icon_name) if member_icon_name else []
            member_rows.append({
                "player_id": pid,
                "name": str(row.get("playerName") or row.get("name") or "Player Name"),
                "league": find_league(row) or (str(row.get("leagueId") or "").upper() or None),
                "icon_url": member_icon_urls[0] if member_icon_urls else None,
            })
        token = _guild_roster_token(authorized_guild_id, member_ids)
        return finish({
            "guild": {
                "id": authorized_guild_id,
                "name": guild_name,
                "member_count": len(member_ids),
                "icon_url": guild_emblem["icon_url"],
                "icon_background": guild_emblem["background_color"],
                "icon_tint": guild_emblem["tint_color"],
            },
            "members": member_rows,
            "roster_token": token,
        })
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else 502
        if status in (400, 404):
            return finish({"error": "The selected player or guild could not be found."}, 404, refund=True)
        print(f"[raid hub] Guild access check failed: {type(exc).__name__}", flush=True)
        return finish({"error": "Guild information is temporarily unavailable."}, 502, refund=True)
    except Exception as exc:
        print(f"[raid hub] Guild access check failed: {type(exc).__name__}: {exc}", flush=True)
        return finish({"error": "Guild information is temporarily unavailable."}, 502, refund=True)
    finally:
        LOOKUP_SLOTS.release()


@app.route("/api/guild/roster", methods=["POST"])
def api_guild_roster():
    """Fetch one guild member roster using a short-lived signed membership capability."""
    if not _same_origin_mutation():
        return jsonify(error="Request rejected."), 403
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Invalid guild roster request."), 400
    player_id = body.get("player_id")
    token = _verify_guild_roster_token(body.get("roster_token"))
    if not isinstance(player_id, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", player_id) or not token or player_id not in token["member_ids"]:
        return jsonify(error="Guild roster request is not authorized."), 403

    cached = _read_guild_roster_cache(token["guild_id"], player_id)
    if cached is not None:
        return jsonify(cached), 200, {"Cache-Control": "no-store"}
    if not LOOKUP_SLOTS.acquire(timeout=8):
        return jsonify(error="The server is busy. Please try again shortly."), 503, {"Retry-After": "5"}
    try:
        raw = get_player_raw_by_id(player_id)
        if _player_id(raw) != player_id or str(raw.get("guildId") or "") != token["guild_id"]:
            return jsonify(error="This player is no longer a member of the authorized guild."), 409
        if not isinstance(raw.get("rosterUnit"), list):
            raise ValueError("Comlink player response did not contain roster data")
        data = build_raid_from_raw(raw, RAID_NAMES, include_assets=True, include_zeta=False)
        portrait = (raw.get("selectedPlayerPortrait") or {}).get("id")
        icon_name = portrait_icon_name(portrait)
        icon_urls = texture_urls(icon_name) if icon_name else []
        league = find_league(raw)
        ally_code = str(raw.get("allyCode") or "")
        if not league and re.fullmatch(r"\d{9}", ally_code):
            try:
                league = find_league(get_arena_raw(ally_code))
            except Exception:
                league = None
        payload = {
            "player": {
                "player_id": player_id,
                "name": str(raw.get("name") or "Player Name"),
                "league": league,
                "icon_url": icon_urls[0] if icon_urls else None,
            },
            "units": data["units"],
        }
        _write_guild_roster_cache(token["guild_id"], player_id, payload)
        return jsonify(payload), 200, {"Cache-Control": "no-store"}
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else 502
        if status in (400, 404):
            return jsonify(error="Player roster could not be found."), 404
        print(f"[raid hub] Guild member roster failed: {type(exc).__name__}", flush=True)
        return jsonify(error="Player roster is temporarily unavailable."), 502
    except Exception as exc:
        print(f"[raid hub] Guild member roster failed: {type(exc).__name__}: {exc}", flush=True)
        return jsonify(error="Player roster is temporarily unavailable."), 502
    finally:
        LOOKUP_SLOTS.release()


@app.route("/api/strategy/assets")
def api_strategy_assets():
    """Game-data-backed ability and status-effect icon catalogue for Strategy guidance."""
    if not LOOKUP_SLOTS.acquire(timeout=0.25):
        return jsonify({"units": {}, "effects": [], "effectIconPriority": [], "warnings": ["The server is busy. Please try again shortly."]}), 503, {"Retry-After": "5"}
    try:
        # Avoid duplicate large catalogue builds when multiple visitors open Strategy together.
        with _STRATEGY_ASSETS_LOCK:
            _ensure_strategy_basic_icon_cache()
            result = _apply_cached_icon_urls(build_strategy_assets())
        return jsonify(result)
    except Exception as e:
        print(f"[raid hub] Strategy asset catalogue unavailable: {type(e).__name__}: {e}", flush=True)
        return jsonify({"units": {}, "effects": [], "effectIconPriority": [], "warnings": ["Strategy assets are temporarily unavailable."]}), 502
    finally:
        LOOKUP_SLOTS.release()


@app.route("/api/fleet/ships")
def api_fleet_ships():
    """Static reinforcement roster with game portraits cached on the Ubuntu VM."""
    try:
        return jsonify(_fleet_ship_catalog())
    except Exception as exc:
        print(f"[raid hub] Fleet ship catalogue unavailable: {type(exc).__name__}: {exc}", flush=True)
        return jsonify({"error": "Fleet ship data is temporarily unavailable."}), 502


@app.route("/api/player/<code>")
def api_player(code):
    if not re.fullmatch(r"\d{9}", code):
        return jsonify(error="Ally code must be 9 digits."), 400

    def record(outcome, profile=None):
        _record_browser_activity(
            "account-search", "account_search", ally_code=code,
            account_name=(profile.get("name") if isinstance(profile, dict) else None),
            result=outcome,
        )

    hit = _player_cache.get(code)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        record("success", hit[1])
        return jsonify(hit[1])
    saved = _read_account_cache("player", code)
    if saved is not None:
        _store_timed_cache(_player_cache, code, saved)
        record("success", saved)
        return jsonify(saved)
    if not LOOKUP_SLOTS.acquire(timeout=0.25):
        record("busy")
        return jsonify(error="The server is busy. Please try again shortly."), 503, {"Retry-After": "5"}
    try:
        try:
            result = build_player(code)
        except requests.ConnectionError:
            record("upstream_error")
            return jsonify(error="The game data service is temporarily unavailable."), 502
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code in (400, 404, 500):
                record("not_found")
                return jsonify(error="No player found."), 404
            record("upstream_error")
            print(f"[raid hub] Player lookup failed: {type(e).__name__}", flush=True)
            return jsonify(error="The player lookup failed. Please try again later."), 502
        except Exception as e:
            record("upstream_error")
            print(f"[raid hub] Player lookup failed: {type(e).__name__}: {e}", flush=True)
            return jsonify(error="The player lookup failed. Please try again later."), 502
    finally:
        LOOKUP_SLOTS.release()
    _store_timed_cache(_player_cache, code, result)
    _write_account_cache("player", code, result)
    record("success", result)
    return jsonify(result)


@app.route("/api/refresh/quota", methods=["GET"])
def api_refresh_quota():
    visitor_hash, cookie_value = _visitor_identity()
    try:
        quota = _refresh_quota(visitor_hash)
    except Exception as e:
        print(f"[raid hub] Refresh quota storage failed: {type(e).__name__}: {e}", flush=True)
        response = make_response(jsonify(error="Refresh availability is temporarily unavailable."), 503)
        return _attach_visitor_cookie(response, cookie_value)
    response = make_response(jsonify(quota))
    return _attach_visitor_cookie(response, cookie_value)


@app.route("/api/refresh/<code>", methods=["POST"])
def api_refresh(code):
    if not re.fullmatch(r"\d{9}", code):
        return jsonify(error="Ally code must be 9 digits."), 400
    if not _same_origin_mutation():
        return jsonify(error="Request rejected."), 403
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or body.get("names") != list(RAID_NAMES):
        return jsonify(error="Invalid refresh request."), 400

    def record(outcome, profile=None):
        _record_browser_activity(
            "account-refresh", "account_refresh", ally_code=code,
            account_name=(profile.get("name") if isinstance(profile, dict) else _known_account_name(code)),
            result=outcome, role=request.headers.get("X-RaidHub-Account-Role"),
        )

    visitor_hash, cookie_value = _visitor_identity()
    try:
        quota, quota_consumed = _refresh_quota(visitor_hash, consume=True, return_consumed=True)
    except Exception as e:
        print(f"[raid hub] Refresh quota storage failed: {type(e).__name__}: {e}", flush=True)
        response = make_response(jsonify(error="Refresh availability is temporarily unavailable."), 503)
        return _attach_visitor_cookie(response, cookie_value)

    if not quota_consumed:
        record("busy")
        response = make_response(jsonify(error="All refreshes have been used. Wait for the next refresh token.", quota=quota), 429)
        response.headers["Retry-After"] = str(max(1, quota["secondsUntilNext"]))
        return _attach_visitor_cookie(response, cookie_value)

    if not LOOKUP_SLOTS.acquire(timeout=0.25):
        record("busy")
        _refund_refresh(visitor_hash)
        quota = _refresh_quota(visitor_hash)
        response = make_response(jsonify(error="The server is busy. Your refresh token has been returned.", quota=quota), 503)
        response.headers["Retry-After"] = "5"
        return _attach_visitor_cookie(response, cookie_value)
    try:
        try:
            player = build_player(code)
            raid_result = build_raid(code, RAID_NAMES)
            _cache_refreshed_account(code, player, raid_result)
        finally:
            LOOKUP_SLOTS.release()
        quota = _refresh_quota(visitor_hash)
        record("success", player)
        response = make_response(jsonify({"player": player, "raid": raid_result, "quota": quota}))
        return _attach_visitor_cookie(response, cookie_value)
    except requests.HTTPError as e:
        record("not_found" if e.response is not None and e.response.status_code in (400, 404) else "upstream_error")
        _refund_refresh(visitor_hash)
        status = 404 if e.response is not None and e.response.status_code in (400, 404) else 502
        message = "No player found." if status == 404 else "The game data service is temporarily unavailable."
        quota = _refresh_quota(visitor_hash)
        response = make_response(jsonify(error=message, quota=quota), status)
        return _attach_visitor_cookie(response, cookie_value)
    except Exception as e:
        record("upstream_error")
        _refund_refresh(visitor_hash)
        print(f"[raid hub] Refresh failed: {type(e).__name__}: {e}", flush=True)
        quota = _refresh_quota(visitor_hash)
        response = make_response(jsonify(error="The refresh failed. Your refresh token has been returned." , quota=quota), 502)
        return _attach_visitor_cookie(response, cookie_value)


# There is intentionally no /api/raw route in the public build.


if __name__ == "__main__":
    _ensure_data_directories()
    print(f"Raid Hub preparing on 127.0.0.1:{PORT} (Comlink: {COMLINK})", flush=True)
    warm_game_icon_cache()
    print("[raid hub] Server ready.", flush=True)
    app.run(host="127.0.0.1", port=PORT, debug=False)
