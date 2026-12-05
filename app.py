"""
SWGOH Raid Hub server.

  python app.py   ->  http://localhost:8000

Serves index.html and exposes:
  GET /api/player/<9-digit ally code>   the data the page needs (name, title, league, guild...)
  GET /api/raw/<9-digit ally code>      the untouched comlink player JSON (for debugging / mapping new fields)

Requires swgoh-comlink running (default http://localhost:3000, see README.md).
"""
import difflib
import hashlib
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from flask import Flask, jsonify, request, send_from_directory

try:
    import psycopg
    from psycopg.types.json import Jsonb
except ImportError:  # Local development can still use the filesystem cache.
    psycopg = None
    Jsonb = None

COMLINK = os.environ.get("COMLINK_URL", "http://localhost:3000").rstrip("/")
PORT = int(os.environ.get("PORT", "8000"))
CACHE_SECONDS = 300          # player lookups are cached for 5 minutes to be kind to the game servers
LANG_FILE = "Loc_ENG_US.txt"  # localization language used for titles
UA = {"User-Agent": "Mozilla/5.0 (SWGOH Raid Hub, personal use)"}
LEAGUE_NAMES = ("CARBONITE", "BRONZIUM", "CHROMIUM", "AURODIUM", "KYBER")
GAMEDATA_PORTRAITS = "https://raw.githubusercontent.com/swgoh-utils/gamedata/main/playerPortrait.json"
GAMEDATA_SKILLS = "https://raw.githubusercontent.com/swgoh-utils/gamedata/main/skill.json"
GAMEDATA_ABILITIES = "https://raw.githubusercontent.com/swgoh-utils/gamedata/main/ability.json"
GAMEDATA_EFFECTS = "https://raw.githubusercontent.com/swgoh-utils/gamedata/main/effect.json.br"
GAMEDATA_EFFECT_PRIORITY = "https://raw.githubusercontent.com/swgoh-utils/gamedata/main/effectIconPriority.json"
# gamedata now ships units only as a brotli-compressed file; the old units.json URL returns 404
GAMEDATA_UNITS = "https://raw.githubusercontent.com/swgoh-utils/gamedata/main/units.json.br"

app = Flask(__name__, static_folder=None)
PROJECT_DIR = Path(__file__).resolve().parent
_player_cache = {}           # ally code -> (timestamp, result)
_loc = {"version": None, "table": {}}

_BACKGROUND_TASKS_LOCK = threading.Lock()
_BACKGROUND_TASKS_STARTED = False

def _background_startup_tasks():
    """Prepare game data and missing icons after Flask is already serving pages."""
    try:
        warm_game_icon_cache()
    except Exception as error:
        print(f"[raid hub] Background icon preparation failed: {error}", flush=True)

@app.before_request
def _start_background_tasks_without_blocking_request():
    global _BACKGROUND_TASKS_STARTED
    if not _BACKGROUND_TASKS_STARTED:
        with _BACKGROUND_TASKS_LOCK:
            if not _BACKGROUND_TASKS_STARTED:
                _BACKGROUND_TASKS_STARTED = True
                threading.Thread(target=_background_startup_tasks, name="raid-hub-warmup", daemon=True).start()



# ---------------------------------------------------------------- comlink helpers
def comlink(path, body):
    r = requests.post(f"{COMLINK}{path}", json=body, timeout=20)
    r.raise_for_status()
    return r.json()


def get_player_raw(code):
    return comlink("/player", {"payload": {"allyCode": code}, "enums": False})


def get_arena_raw(code):
    return comlink("/getPlayerArena", {"payload": {"allyCode": code, "playerDetailsOnly": True}, "enums": False})


def get_guild_raw(guild_id):
    return comlink("/guild", {"payload": {"guildId": guild_id, "includeRecentGuildActivityInfo": False}, "enums": False})


def get_localization():
    """Download the English text table once per game version (it is big, so it is cached in memory)."""
    meta = comlink("/metadata", {"payload": {}, "enums": False})
    version = meta.get("latestLocalizationBundleVersion")
    if version and version == _loc["version"]:
        return _loc["table"]
    bundle = comlink("/localization", {"unzip": True, "payload": {"id": version}, "enums": False})
    text = ""
    for name, content in bundle.items():
        if name.startswith(LANG_FILE) or name.startswith("Loc_ENG_US"):
            text = content
            break
    table = {}
    for line in text.splitlines():
        if line.startswith("#") or "|" not in line:
            continue
        key, _, value = line.partition("|")
        table[key.strip()] = value.strip()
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
_probe_cache = {}       # url -> (ok, status)
_portrait_data = {}     # filled once from the swgoh-utils gamedata repo


def probe(url):
    if url in _probe_cache:
        return _probe_cache[url]
    ok, status = False, None
    try:
        r = requests.get(url, stream=True, timeout=5, headers=UA)
        status = r.status_code
        ok = status == 200 and r.headers.get("content-type", "").startswith("image")
        r.close()
    except Exception as e:
        status = type(e).__name__
    _probe_cache[url] = (ok, status)
    return _probe_cache[url]


def pick_working(urls, tried):
    """Test all candidate urls in parallel, return the first (in priority order) that really is an image."""
    urls = [u for u in dict.fromkeys(urls) if u]
    with ThreadPoolExecutor(8) as ex:
        results = list(ex.map(probe, urls))
    for u, (ok, status) in zip(urls, results):
        tried.append({"url": u, "ok": ok, "status": status})
    for u, (ok, _) in zip(urls, results):
        if ok:
            return u
    return None


def texture_urls(name):
    if not name:
        return []
    name = str(name)
    names = [name] if name.startswith("tex.") else [name, "tex." + name]
    return [f"https://game-assets.swgoh.gg/textures/{n}.png" for n in names]


def unit_urls(base_id, thumb=None):
    """Portrait candidates, best first. `thumb` is the game's own texture name (e.g. 'tex.charui_ig-90') from gamedata:
    it can't be guessed from the base id (IG90 -> ig-90, BISHOP -> colonelward, RACCOON -> rotta ...)."""
    if not base_id:
        return []
    b = str(base_id).split(":")[0].lower()
    urls = texture_urls(thumb) if thumb else []
    return urls + [f"https://swgoh.gg/game-asset/u/{b}/", f"https://game-assets.swgoh.gg/textures/tex.charui_{b}.png"]


def abs_url(u):
    if not u:
        return None
    if u.startswith("//"):
        return "https:" + u
    if u.startswith("/"):
        return "https://swgoh.gg" + u
    return u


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
            r = requests.get(GAMEDATA_PORTRAITS, timeout=15, headers=UA)
            r.raise_for_status()
            _portrait_data["d"] = r.json()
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
        r = requests.get(f"https://swgoh.gg/api/player/{code}/", headers=UA, timeout=8)
        if r.status_code == 200:
            return r.json().get("data", {}) or {}
    except Exception:
        pass
    return {}


def leader_id(raw, gg):
    """Squad leader of the character arena. A profile can also be the fleet (ship) squad: skip ships/capital ships."""
    utable = get_unit_table() or {}
    for prof in raw.get("pvpProfile") or []:
        for cell in ((prof.get("squad") or {}).get("cell") or [])[:1]:
            d = cell.get("unitDefId") or cell.get("unitId")
            if not d:
                continue
            base = str(d).split(":")[0]
            if utable and not utable.get(base, {}).get("char"):
                continue
            return base
    return gg.get("arena_leader_base_id")


def build_player(code):
    raw = get_player_raw(code)
    tried = []

    # --- guild
    guild_name, members, guild_member_league = raw.get("guildName") or "No guild", 0, None
    if raw.get("guildId"):
        try:
            g = get_guild_raw(raw["guildId"]).get("guild", {})
            for m in g.get("member", []):
                if m.get("playerId") == raw.get("playerId"):
                    guild_member_league = find_league(m) or (str(m.get("leagueId")).upper() if m.get("leagueId") else None)
            prof = g.get("profile", {})
            guild_name = prof.get("name", guild_name)
            members = prof.get("memberCount", len(g.get("member", [])))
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
    icon = pick_working(icon_candidates, tried) if icon_candidates else None
    if not icon or not league:
        gg = get_gg(code)
    if not league and gg.get("league_name"):
        league = str(gg["league_name"]).upper()
    if not league:
        print(f"[raid hub] league NOT found for {code}. League-related fields in the response:")
        for h in hints or ["(none at all)"]:
            print("    ", h)
    if not icon and gg.get("portrait_image"):
        icon = pick_working([abs_url(gg["portrait_image"])], tried)

    # --- big right-hand image: arena squad leader, else the player icon
    lid = leader_id(raw, gg)      # only reported in debug info now
    portrait = icon      # the faded art on the right is the player's own portrait, the same image as the icon next to the name
    if not icon:
        icon = portrait

    # --- guild emblem (may stay None; the page then shows its built-in emblem)
    logo = raw.get("guildBannerLogo") or raw.get("guildLogoBackground")
    guild_icon = pick_working(texture_urls(logo), tried) if logo else None

    return {
        "code": code,
        "name": raw.get("name", "Unknown"),
        "title": resolve_title(raw) or "No title",
        "league": league,
        "icon": icon,
        "portrait": portrait,
        "guild": {"name": guild_name, "members": members, "icon": 0, "iconUrl": guild_icon},
        "debug": {
            "portraitId": portrait_id, "portraitIconName": icon_name,
            "titleId": (raw.get("selectedPlayerTitle") or {}).get("id"),
            "guildLogoIds": {k: raw.get(k) for k in ("guildBannerLogo", "guildBannerColor", "guildLogoBackground")},
            "leaderId": lid, "level": raw.get("level"), "leagueHints": hints, "tried": tried,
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
        r = requests.get(GAMEDATA_SKILLS, timeout=30, headers=UA)
        r.raise_for_status()
        data = r.json()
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
        r = requests.get(GAMEDATA_UNITS, timeout=60, headers=UA)
        r.raise_for_status()
        try:
            data = json.loads(r.content)                       # in case it is ever served uncompressed
        except ValueError:
            data = json.loads(_brotli_decompress(r.content))
        data = data.get("data") if isinstance(data, dict) else data
        table = {}
        for e in data or []:
            base = e.get("baseId") if isinstance(e, dict) else None
            if not base:
                continue
            t = table.setdefault(str(base), {
                "side": None, "thumb": None, "char": e.get("combatType") == 1,
                "skillRefs": [], "directAbilityRefs": [],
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
            if not t["directAbilityRefs"]:
                t["directAbilityRefs"] = [
                    e[k] for k in ("basicAttackRef", "limitBreakRef", "leaderAbilityRef", "uniqueAbilityRef")
                    if isinstance(e.get(k), str) and e.get(k)
                ]
        if not table:
            raise ValueError("no units found in units data")
        _units["t"] = table
        return table
    except Exception as ex:
        print(f"[raid hub] unit data unavailable (portraits use guessed names, teams a default side): {ex}")
        _units["failed_at"] = time.time()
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
    for url in urls:
        try:
            response = requests.get(url, timeout=60, headers=UA)
            response.raise_for_status()
            try:
                payload = json.loads(response.content)
            except (ValueError, UnicodeDecodeError):
                if compressed or url.endswith(".br"):
                    payload = json.loads(_brotli_decompress(response.content))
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
    """Stable database key for a SWGOH texture identifier."""
    key = str(icon_name or "").strip()
    if not key:
        return None
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", key).strip("._-")[:72] or "game-icon"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
    return f"{safe}-{digest}.png"


def _ensure_icon_db():
    """Create the Neon icon table and refresh this process' filename index."""
    global _GAME_ICON_DB_READY, _GAME_ICON_DB_FAILED_AT, _GAME_ICON_FILENAMES
    if not _database_url() or psycopg is None:
        return False
    if _GAME_ICON_DB_READY:
        return True
    with _GAME_ICON_DB_LOCK:
        if _GAME_ICON_DB_READY:
            return True
        if time.time() - _GAME_ICON_DB_FAILED_AT < 30:
            return False
        try:
            with _account_db_connect() as conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS game_icons (
                        filename TEXT PRIMARY KEY,
                        content_type TEXT NOT NULL DEFAULT 'image/png',
                        content BYTEA NOT NULL,
                        byte_size BIGINT NOT NULL,
                        saved_at BIGINT NOT NULL
                    )
                """)
                rows = conn.execute("SELECT filename FROM game_icons").fetchall()
            _GAME_ICON_FILENAMES = {row[0] for row in rows}
            _GAME_ICON_DB_READY = True
            _GAME_ICON_DB_FAILED_AT = 0
            print(f"[raid hub] Neon icon store ready ({len(_GAME_ICON_FILENAMES)} icons indexed).", flush=True)
            return True
        except Exception as error:
            _GAME_ICON_DB_FAILED_AT = time.time()
            print(f"[raid hub] Neon icon store unavailable: {error}", flush=True)
            return False


def _cached_game_icon_url(icon_name):
    filename = _game_icon_filename(icon_name)
    if filename and _ensure_icon_db() and filename in _GAME_ICON_FILENAMES:
        return f"/raid/icons/{filename}"
    return None


def _game_icon_urls(icon_name):
    """Prefer the Neon-backed endpoint; use the game asset host if not cached."""
    cached = _cached_game_icon_url(icon_name)
    return [cached] if cached else _game_asset_urls(icon_name)


def _store_game_icon(filename, content):
    global _GAME_ICON_FILENAMES
    if not filename or not content or not content.startswith(PNG_SIGNATURE):
        return False
    if not _ensure_icon_db():
        return False
    try:
        with _account_db_connect() as conn:
            conn.execute("""
                INSERT INTO game_icons (filename, content_type, content, byte_size, saved_at)
                VALUES (%s, 'image/png', %s, %s, %s)
                ON CONFLICT (filename) DO UPDATE SET
                    content_type=EXCLUDED.content_type,
                    content=EXCLUDED.content,
                    byte_size=EXCLUDED.byte_size,
                    saved_at=EXCLUDED.saved_at
            """, (filename, content, len(content), int(time.time())))
        _GAME_ICON_FILENAMES.add(filename)
        return True
    except Exception as error:
        print(f"[raid hub] Could not store icon {filename} in Neon: {error}", flush=True)
        return False


def _cache_one_game_icon(icon_name):
    """Download a missing texture and store its bytes directly in Neon."""
    filename = _game_icon_filename(icon_name)
    if filename is None:
        return False
    if _cached_game_icon_url(icon_name):
        return True
    for url in _game_asset_urls(icon_name):
        try:
            response = requests.get(url, timeout=(6, 20), headers=UA)
            response.raise_for_status()
            content = response.content
            if content.startswith(PNG_SIGNATURE):
                return _store_game_icon(filename, content)
        except Exception:
            continue
    return False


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
        key: cached_url
        for key in keys
        for cached_url in [_cached_game_icon_url(key)]
        if cached_url
    }
    cached = len(icon_files)
    asset_data["iconFiles"] = icon_files
    asset_data["iconCache"] = {
        "storage": "Neon PostgreSQL",
        "total": len(keys),
        "cached": cached,
        "missing": len(keys) - cached,
    }
    return asset_data


def warm_game_icon_cache():
    """Build the Strategy catalogue and fetch only icons absent from Neon.

    This function is deliberately called from a daemon thread after the web
    server has begun accepting requests; it must never delay the homepage.
    """
    started = time.monotonic()
    try:
        assets = build_strategy_assets()
    except Exception as ex:
        print(f"[raid hub] Game icon catalogue unavailable; will retry when Strategy opens: {ex}")
        return dict(_GAME_ICON_CACHE_STATS)

    # Neon may be waking from scale-to-zero. This is background work, so allow
    # it time to resume before deciding the icon store is unavailable.
    if _database_url():
        for attempt in range(4):
            if _ensure_icon_db():
                break
            if attempt < 3:
                time.sleep(10)

    icon_keys = _all_game_icon_keys(assets)
    missing = [key for key in icon_keys if not _cached_game_icon_url(key)]
    cached_before = len(icon_keys) - len(missing)
    # Publish the catalogue immediately. Missing icons temporarily use their
    # remote game-asset URLs while the background downloader fills Neon.
    _strategy_assets_cache["data"] = _apply_cached_icon_urls(assets)
    downloaded = 0
    failed = 0

    if missing:
        print(f"[raid hub] Caching {len(missing)} game ability/status icons in Neon (first run only)...", flush=True)
        with ThreadPoolExecutor(max_workers=12) as executor:
            for completed, success in enumerate(executor.map(_cache_one_game_icon, missing), 1):
                if success:
                    downloaded += 1
                else:
                    failed += 1
                if completed % 100 == 0 or completed == len(missing):
                    print(f"[raid hub] Icon cache: {completed}/{len(missing)} checked", flush=True)

    _apply_cached_icon_urls(assets)
    stats = {
        "total": len(icon_keys),
        "cached": cached_before + downloaded,
        "downloaded": downloaded,
        "missing": failed,
    }
    _GAME_ICON_CACHE_STATS.update(stats)
    _strategy_assets_cache["data"] = assets
    print(
        f"[raid hub] Game icon cache ready: {stats['cached']}/{stats['total']} in Neon, "
        f"{stats['missing']} unavailable, {time.monotonic() - started:.1f}s.",
        flush=True,
    )
    return stats


def _ref_id(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("id", "skillId", "skillReference", "abilityReference", "abilityId"):
            if isinstance(value.get(key), str):
                return value[key]
    return None


def _localized_or_pretty(key, localization, fallback_id):
    if key and localization.get(key):
        return localization[key]
    return prettify(fallback_id or key or "Unknown")


_strategy_assets_cache = {"data": None, "built_at": 0, "failed_at": 0}
STRATEGY_ASSET_CACHE_SECONDS = 21600

# Persistent game-icon cache in Neon. No icon files are required in the deploy ZIP.
_GAME_ICON_DB_LOCK = threading.RLock()
_GAME_ICON_DB_READY = False
_GAME_ICON_DB_FAILED_AT = 0
_GAME_ICON_FILENAMES = set()
_GAME_ICON_CACHE_STATS = {"total": 0, "cached": 0, "downloaded": 0, "missing": 0}
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# Account cache: Neon PostgreSQL is authoritative on hosted deployments.
# Local JSON files remain as a development fallback and as a one-time migration source.
ACCOUNT_DATA_CACHE_DIR = PROJECT_DIR / "cache" / "accounts"
_ACCOUNT_DATA_CACHE_LOCK = threading.RLock()
_ACCOUNT_DB_LOCK = threading.RLock()
_ACCOUNT_DB_READY = False
_ACCOUNT_DB_FAILED_AT = 0


def _account_cache_path(kind, code, variant=None):
    if not re.fullmatch(r"\d{9}", str(code)):
        raise ValueError("Invalid ally code for account cache")
    suffix = f"_{variant}" if variant else ""
    return ACCOUNT_DATA_CACHE_DIR / str(code) / f"{kind}{suffix}.json"


def _database_url():
    return os.environ.get("DATABASE_URL", "").strip()


def _account_db_connect():
    url = _database_url()
    if not url or psycopg is None:
        return None
    # Neon connection strings use TLS. Keep connection attempts bounded so a
    # sleeping free database cannot hold up the whole web application.
    return psycopg.connect(url, connect_timeout=5, sslmode="require")


def _ensure_account_db():
    global _ACCOUNT_DB_READY, _ACCOUNT_DB_FAILED_AT
    if not _database_url() or psycopg is None:
        return False
    if _ACCOUNT_DB_READY:
        return True
    with _ACCOUNT_DB_LOCK:
        if _ACCOUNT_DB_READY:
            return True
        if time.time() - _ACCOUNT_DB_FAILED_AT < 30:
            return False
        try:
            with _account_db_connect() as conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS account_cache (
                        ally_code VARCHAR(9) NOT NULL,
                        cache_kind VARCHAR(16) NOT NULL,
                        cache_variant VARCHAR(64) NOT NULL DEFAULT '',
                        cache_version INTEGER NOT NULL DEFAULT 1,
                        saved_at BIGINT NOT NULL,
                        data JSONB NOT NULL,
                        PRIMARY KEY (ally_code, cache_kind, cache_variant)
                    )
                """)
            _ACCOUNT_DB_READY = True
            _ACCOUNT_DB_FAILED_AT = 0
            print("[raid hub] Neon account cache connected.", flush=True)
            return True
        except Exception as error:
            _ACCOUNT_DB_FAILED_AT = time.time()
            print(f"[raid hub] Neon unavailable; using local cache for now: {error}", flush=True)
            return False


def _read_local_account_cache(kind, code, variant=None):
    path = _account_cache_path(kind, code, variant)
    try:
        with _ACCOUNT_DATA_CACHE_LOCK, path.open("r", encoding="utf-8") as handle:
            saved = json.load(handle)
        if isinstance(saved, dict) and saved.get("version") == 1 and "data" in saved:
            return saved["data"]
    except (OSError, ValueError, TypeError):
        pass
    return None


def _write_local_account_cache(kind, code, data, variant=None):
    path = _account_cache_path(kind, code, variant)
    payload = {"version": 1, "savedAt": int(time.time()), "data": data}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_name(path.name + f".{threading.get_ident()}.tmp")
        with _ACCOUNT_DATA_CACHE_LOCK:
            with temp_path.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, path)
        return True
    except (OSError, TypeError, ValueError) as error:
        print(f"[raid hub] Could not persist local {kind} cache for {code}: {error}", flush=True)
        return False


def _read_account_cache(kind, code, variant=None):
    if _ensure_account_db():
        try:
            with _account_db_connect() as conn:
                row = conn.execute(
                    "SELECT cache_version, data FROM account_cache WHERE ally_code=%s AND cache_kind=%s AND cache_variant=%s",
                    (str(code), kind, variant or ""),
                ).fetchone()
            if row and row[0] == 1:
                return row[1]
        except Exception as error:
            print(f"[raid hub] Neon read failed for {kind}/{code}: {error}", flush=True)
    return _read_local_account_cache(kind, code, variant)


def _write_account_cache(kind, code, data, variant=None):
    saved_at = int(time.time())
    if _ensure_account_db():
        try:
            with _account_db_connect() as conn:
                conn.execute("""
                    INSERT INTO account_cache
                        (ally_code, cache_kind, cache_variant, cache_version, saved_at, data)
                    VALUES (%s, %s, %s, 1, %s, %s)
                    ON CONFLICT (ally_code, cache_kind, cache_variant)
                    DO UPDATE SET cache_version=1, saved_at=EXCLUDED.saved_at, data=EXCLUDED.data
                """, (str(code), kind, variant or "", saved_at, Jsonb(data)))
            return True
        except Exception as error:
            print(f"[raid hub] Neon write failed for {kind}/{code}: {error}", flush=True)
    return _write_local_account_cache(kind, code, data, variant)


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
)
STRATEGY_REQUIRED_UNITS = STRATEGY_UNITS[:5]
STRATEGY_EFFECT_TYPE_OVERRIDES = {
    "ontherun": "debuff",
    "bleed": "debuff",
    "expose": "debuff",
}


def _strategy_effect_type(row, display_name):
    """Preserve status metadata from game data and fill known SWGoH effect types."""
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
    normalized_name = re.sub(r"[^a-z0-9]+", "", str(display_name or "").lower())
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
        direct_refs = list(unit_def.get("directAbilityRefs") or [])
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
        for ability_id in direct_refs:
            ability = ability_by_id.get(str(ability_id), {})
            if not ability or str(ability_id) in seen_ability_ids:
                continue
            seen_ability_ids.add(str(ability_id))
            name_key = ability.get("nameKey")
            icon_key = ability.get("icon") or ability.get("iconName")
            abilities.append({
                "id": str(ability_id),
                "name": _localized_or_pretty(name_key, localization, ability_id),
                "nameKey": name_key,
                "skillId": None,
                "skillType": None,
                "icon": icon_key,
                "iconUrls": _game_asset_urls(icon_key),
            })
        units[display_name] = {"baseId": base_id, "abilities": abilities}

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
    ))
    if complete_catalogue:
        _strategy_assets_cache.update({"data": result, "built_at": now, "failed_at": 0})
    else:
        _strategy_assets_cache.update({"data": result, "built_at": now - STRATEGY_ASSET_CACHE_SECONDS, "failed_at": now})
    return result


def build_raid(code, names):
    raw = get_player_raw(code)
    ztable = get_zeta_table()
    utable = get_unit_table() or {}
    roster = {}
    for u in raw.get("rosterUnit") or []:
        base = str(u.get("definitionId", "")).split(":")[0]
        rel = (u.get("relic") or {}).get("currentTier") or 0
        roster[base] = {
            "stars": u.get("currentRarity") or 0,
            "level": u.get("currentLevel") or 0,
            "gear": u.get("currentTier") or 0,
            "relic": rel - 2 if rel >= 2 else 0,     # comlink: relic tier 2 = R0, 3 = R1 ...
            "zetas": count_zetas(u, ztable) if ztable else {"have": 0, "total": 0},
        }
    idx = unit_name_index()
    units, unmatched = {}, []
    for name in names:
        key = norm_name(name)
        ids = idx.get(key)
        if not ids:
            close = difflib.get_close_matches(key, list(idx), n=1, cutoff=0.88)
            ids = idx.get(close[0]) if close else None
        if not ids:
            unmatched.append(name)
            units[name] = {"name": name, "owned": False, "stars": 0, "gear": 0, "relic": 0, "icons": []}
            continue
        # several ids can share a name (e.g. a PvE-only twin): prefer the one the player owns, then a real player unit
        base = next((i for i in ids if i in roster), None) or next((i for i in ids if i in utable), ids[0])
        r = roster.get(base)
        units[name] = {
            "name": name, "baseId": base, "owned": r is not None,
            "stars": r["stars"] if r else 0, "level": r["level"] if r else 0, "gear": r["gear"] if r else 0, "relic": r["relic"] if r else 0,
            "icons": unit_urls(base, utable.get(base, {}).get("thumb")),
            "zetas": r["zetas"] if r else {"have": 0, "total": 0},
            "side": utable.get(base, {}).get("side"),
        }
    return {"units": units, "unmatched": unmatched, "zetaData": ztable is not None}


# ---------------------------------------------------------------- routes
@app.route("/")
def index():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), "index.html")


@app.route("/leagues/<path:name>")
def league_file(name):
    return send_from_directory(os.path.join(os.path.dirname(os.path.abspath(__file__)), "leagues"), name)


@app.route("/raid/icons/<path:filename>")
def neon_game_icon(filename):
    """Serve a PNG from Neon; icon files are not read from the project directory."""
    if "/" in filename or "\\" in filename or not filename.lower().endswith(".png"):
        return "Not found", 404
    if not _ensure_icon_db():
        return "Icon store unavailable", 503
    try:
        with _account_db_connect() as conn:
            row = conn.execute(
                "SELECT content, content_type FROM game_icons WHERE filename=%s",
                (filename,),
            ).fetchone()
        if not row:
            return "Not found", 404
        from flask import Response
        return Response(bytes(row[0]), mimetype=row[1], headers={"Cache-Control": "public, max-age=31536000, immutable"})
    except Exception as error:
        print(f"[raid hub] Neon icon read failed for {filename}: {error}", flush=True)
        return "Icon store unavailable", 503


@app.route("/raid/<path:name>")
def raid_file(name):
    return send_from_directory(os.path.join(os.path.dirname(os.path.abspath(__file__)), "raid"), name)


@app.route("/api/raid/<code>")
def api_raid(code):
    if not re.fullmatch(r"\d{9}", code):
        return jsonify(error="Ally code must be 9 digits."), 400
    names = request.args.getlist("n")[:60]
    cache_key = (code, tuple(names))
    force_refresh = request.args.get("refresh") == "1"
    if not force_refresh:
        hit = _raid_cache.get(cache_key)
        if hit and time.time() - hit[0] < CACHE_SECONDS:
            return jsonify(hit[1])
        # Persistent cache is used across application restarts, until manually refreshed.
        variant = hashlib.sha256("\n".join(names).encode("utf-8")).hexdigest()[:16]
        saved = _read_account_cache("raid", code, variant)
        if saved is not None:
            _raid_cache[cache_key] = (time.time(), saved)
            return jsonify(saved)
    try:
        result = build_raid(code, names)
    except requests.exceptions.ConnectionError:
        return jsonify(error="Can't reach comlink. Is it running? (docker ps should list swgoh-comlink)"), 502
    except Exception as e:
        return jsonify(error=f"Raid lookup failed: {e}"), 502
    _raid_cache[cache_key] = (time.time(), result)
    variant = hashlib.sha256("\n".join(names).encode("utf-8")).hexdigest()[:16]
    _write_account_cache("raid", code, result, variant)
    return jsonify(result)


@app.route("/api/strategy/assets")
def api_strategy_assets():
    """Game-data-backed ability and status-effect icon catalogue for Strategy guidance."""
    try:
        assets = _strategy_assets_cache.get("data")
        if assets is None:
            return jsonify({"status": "loading", "units": {}, "effects": [], "abilityCatalog": [], "warnings": []}), 202
        return jsonify(_apply_cached_icon_urls(assets))
    except Exception as e:
        print(f"[raid hub] Strategy asset catalogue unavailable: {e}")
        return jsonify({"units": {}, "effects": [], "effectIconPriority": [], "warnings": [str(e)]}), 502


@app.route("/api/player/<code>")
def api_player(code):
    if not re.fullmatch(r"\d{9}", code):
        return jsonify(error="Ally code must be 9 digits."), 400
    force_refresh = request.args.get("refresh") == "1"
    if not force_refresh:
        hit = _player_cache.get(code)
        if hit and time.time() - hit[0] < CACHE_SECONDS:
            return jsonify(hit[1])
        # Persistent cache is used across application restarts, until manually refreshed.
        saved = _read_account_cache("player", code)
        if saved is not None:
            _player_cache[code] = (time.time(), saved)
            return jsonify(saved)
    try:
        result = build_player(code)
    except requests.ConnectionError:
        return jsonify(error=f"Can't reach comlink at {COMLINK}. Is it running?"), 502
    except requests.HTTPError as e:
        # comlink answers with an error status when the ally code doesn't exist
        if e.response is not None and e.response.status_code in (400, 404, 500):
            return jsonify(error="No player found."), 404
        return jsonify(error=f"Comlink error ({e.response.status_code if e.response is not None else '?'})."), 502
    _player_cache[code] = (time.time(), result)
    _write_account_cache("player", code, result)
    return jsonify(result)


@app.route("/api/raw/<code>")
def api_raw(code):
    if not re.fullmatch(r"\d{9}", code):
        return jsonify(error="Ally code must be 9 digits."), 400
    try:
        return jsonify(get_player_raw(code))
    except Exception as e:
        return jsonify(error=str(e)), 502


if __name__ == "__main__":
    print(f"Raid Hub starting on port {PORT}  (comlink: {COMLINK})", flush=True)
    app.run(host="0.0.0.0", port=PORT, debug=False, threaded=True)
