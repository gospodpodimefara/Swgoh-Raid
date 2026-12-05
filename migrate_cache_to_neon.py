"""Import the existing cache/accounts JSON files into Neon.

Run locally from the project directory after setting DATABASE_URL:
    python migrate_cache_to_neon.py

The script never deletes or modifies the source JSON files.
"""
import json
import os
import re
import sys
from pathlib import Path

from app import _ensure_account_db, _write_account_cache

ROOT = Path(__file__).resolve().parent
CACHE_ROOT = ROOT / "cache" / "accounts"


def main():
    if not os.environ.get("DATABASE_URL"):
        print("Set DATABASE_URL to your Neon connection string first.")
        return 2
    if not _ensure_account_db():
        print("Could not connect to Neon. Check DATABASE_URL and try again.")
        return 1

    imported = 0
    skipped = 0
    for path in sorted(CACHE_ROOT.glob("*/*.json")):
        code = path.parent.name
        if not re.fullmatch(r"\d{9}", code):
            skipped += 1
            continue
        if path.name == "player.json":
            kind, variant = "player", None
        elif path.name.startswith("raid_") and path.name.endswith(".json"):
            kind, variant = "raid", path.stem.removeprefix("raid_")
        else:
            skipped += 1
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict) or payload.get("version") != 1 or "data" not in payload:
                skipped += 1
                continue
            if _write_account_cache(kind, code, payload["data"], variant):
                imported += 1
                print(f"Imported {kind} cache for ally code {code}.")
            else:
                skipped += 1
        except Exception as error:
            skipped += 1
            print(f"Skipped {path}: {error}")

    print(f"Finished. Imported {imported} cache records; skipped {skipped}.")
    print("The original cache files were left untouched.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
