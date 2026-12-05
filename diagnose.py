"""
python diagnose.py <ally code>

Writes diagnostic.json: the player data comlink returns (long lists shortened) plus what the
server worked out and which image URLs it tried. Send me that file if anything is still missing.
(comlink must be running: start the site once with start.py first.)
"""
import json
import sys

from app import build_player, get_player_raw

code = (sys.argv[1] if len(sys.argv) > 1 else input("Ally code (9 digits): ")).replace("-", "").strip()
raw = get_player_raw(code)
for k, v in list(raw.items()):
    if isinstance(v, list) and len(v) > 8:
        raw[k] = f"<list of {len(v)} items, first: {json.dumps(v[0])[:300]}>"
out = {"comlink_player": raw, "built_for_page": build_player(code)}
with open("diagnostic.json", "w", encoding="utf-8") as f:
    json.dump(out, f, indent=2, ensure_ascii=False)
print("Wrote diagnostic.json")
