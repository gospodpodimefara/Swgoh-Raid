#!/usr/bin/env python3
"""Create a portable, read-only JSON export of RaidHub anonymous activity records.

Run on the Ubuntu host, not inside the public web application:
  sudo python3 /srv/raidhub/app/export-activity.py
  sudo python3 /srv/raidhub/app/export-activity.py --output-dir /mnt/your-private-export-folder

The source JSONL file is never modified or deleted.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parent
RAIDHUB_ROOT = APP_DIR.parent
DEFAULT_INPUT = RAIDHUB_ROOT / "data" / "security" / "activity.jsonl"
DEFAULT_OUTPUT_DIR = RAIDHUB_ROOT / "data" / "security" / "exports"
VALID_EVENTS = {
    "site_entry", "account_search", "account_saved", "account_selected", "account_present",
    "raid_readiness_check", "guild_readiness_opened", "account_refresh",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export RaidHub activity as a portable JSON file.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="Source activity.jsonl file")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Private destination directory")
    return parser.parse_args()


def read_events(path: Path) -> tuple[list[dict[str, Any]], int]:
    events: list[dict[str, Any]] = []
    skipped = 0
    if not path.exists():
        return events, skipped
    if path.is_symlink() or not path.is_file():
        raise ValueError("The activity log path must be a regular, non-symlink file.")

    allowed = {
        "schema_version", "event_id", "event", "timestamp_utc", "timestamp_unix",
        "visitor_id", "session_id", "ally_code", "account_name", "result", "role",
    }
    with path.open("r", encoding="utf-8") as source:
        for line in source:
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                skipped += 1
                continue
            if not isinstance(item, dict) or item.get("event") not in VALID_EVENTS:
                skipped += 1
                continue
            visitor_id = item.get("visitor_id")
            session_id = item.get("session_id")
            timestamp_utc = item.get("timestamp_utc")
            timestamp_unix = item.get("timestamp_unix")
            if (not isinstance(visitor_id, str) or not re.fullmatch(r"[a-f0-9]{64}", visitor_id)
                    or not isinstance(session_id, str) or not re.fullmatch(r"[a-f0-9]{64}", session_id)
                    or not isinstance(timestamp_utc, str)
                    or not isinstance(timestamp_unix, (int, float))
                    or not math.isfinite(float(timestamp_unix))):
                skipped += 1
                continue

            # Export only the known schema fields; unexpected fields (including any IP field)
            # are deliberately discarded rather than copied into the portable file.
            clean = {key: value for key, value in item.items() if key in allowed}
            code = clean.get("ally_code")
            if code is not None and (not isinstance(code, str) or not re.fullmatch(r"\d{9}", code)):
                clean.pop("ally_code", None)
            name = clean.get("account_name")
            if name is not None:
                if not isinstance(name, str):
                    clean.pop("account_name", None)
                else:
                    clean["account_name"] = name.strip()[:100] or None
            if clean.get("result") not in {None, "success", "opened", "not_found", "busy", "upstream_error", "invalid_data"}:
                clean.pop("result", None)
            if clean.get("role") not in {None, "main", "alt"}:
                clean.pop("role", None)
            events.append(clean)
    events.sort(key=lambda item: (float(item["timestamp_unix"]), str(item.get("event_id", ""))))
    return events, skipped


def aggregate(events: list[dict[str, Any]]) -> dict[str, Any]:
    visitors: dict[str, dict[str, Any]] = {}
    global_accounts: dict[str, dict[str, Any]] = {}
    counts: Counter[str] = Counter()

    for event in events:
        event_type = event["event"]
        counts[event_type] += 1
        visitor_id = event["visitor_id"]
        session_id = event["session_id"]
        timestamp = event.get("timestamp_utc")
        ally_code = event.get("ally_code")
        account_name = event.get("account_name")

        visitor = visitors.setdefault(visitor_id, {
            "visitor_id": visitor_id,
            "first_seen": timestamp,
            "last_seen": timestamp,
            "session_count": 0,
            "sessions": {},
            "accounts": {},
            "event_counts": {},
        })
        if timestamp and (not visitor["first_seen"] or timestamp < visitor["first_seen"]):
            visitor["first_seen"] = timestamp
        if timestamp and (not visitor["last_seen"] or timestamp > visitor["last_seen"]):
            visitor["last_seen"] = timestamp

        session = visitor["sessions"].setdefault(session_id, {
            "session_id": session_id,
            "started_at": timestamp if event_type == "site_entry" else None,
            "last_activity_at": timestamp,
            "event_count": 0,
        })
        if event_type == "site_entry" and not session["started_at"]:
            session["started_at"] = timestamp
        if timestamp and (not session["last_activity_at"] or timestamp > session["last_activity_at"]):
            session["last_activity_at"] = timestamp
        session["event_count"] += 1
        visitor["event_counts"][event_type] = visitor["event_counts"].get(event_type, 0) + 1

        if isinstance(ally_code, str) and len(ally_code) == 9 and ally_code.isdigit():
            account = visitor["accounts"].setdefault(ally_code, {
                "ally_code": ally_code,
                "account_names": {},
                "first_seen": timestamp,
                "last_seen": timestamp,
                "searches": 0,
                "successful_searches": 0,
                "failed_searches": 0,
                "readiness_checks": 0,
                "guild_readiness_opens": 0,
                "account_saves": [],
                "account_selections": [],
                "saved_account_presence": [],
                "refreshes": 0,
                "last_used_role": None,
            })
            if timestamp and (not account["first_seen"] or timestamp < account["first_seen"]):
                account["first_seen"] = timestamp
            if timestamp and (not account["last_seen"] or timestamp > account["last_seen"]):
                account["last_seen"] = timestamp

            if isinstance(account_name, str) and account_name.strip():
                name = account_name.strip()
                seen_name = account["account_names"].setdefault(name, {"name": name, "first_seen": timestamp, "last_seen": timestamp})
                if timestamp and (not seen_name["first_seen"] or timestamp < seen_name["first_seen"]):
                    seen_name["first_seen"] = timestamp
                if timestamp and (not seen_name["last_seen"] or timestamp > seen_name["last_seen"]):
                    seen_name["last_seen"] = timestamp

            if event_type == "account_search":
                account["searches"] += 1
                if event.get("result") == "success":
                    account["successful_searches"] += 1
                else:
                    account["failed_searches"] += 1
            elif event_type == "raid_readiness_check":
                account["readiness_checks"] += 1
            elif event_type == "guild_readiness_opened":
                account["guild_readiness_opens"] += 1
            elif event_type == "account_refresh":
                account["refreshes"] += 1
            elif event_type == "account_saved":
                account["account_saves"].append({"timestamp": timestamp, "role": event.get("role")})
                account["last_used_role"] = event.get("role")
            elif event_type == "account_selected":
                account["account_selections"].append({"timestamp": timestamp, "role": event.get("role")})
                account["last_used_role"] = event.get("role")
            elif event_type == "account_present":
                account["saved_account_presence"].append({"timestamp": timestamp, "role": event.get("role")})

            global_account = global_accounts.setdefault(ally_code, {
                "ally_code": ally_code,
                "account_names": {},
                "visitor_ids": set(),
                "searches": 0,
                "readiness_checks": 0,
                "guild_readiness_opens": 0,
                "saved_account_presence_events": 0,
                "refreshes": 0,
            })
            global_account["visitor_ids"].add(visitor_id)
            if isinstance(account_name, str) and account_name.strip():
                name = account_name.strip()
                seen_name = global_account["account_names"].setdefault(name, {"name": name, "first_seen": timestamp, "last_seen": timestamp})
                if timestamp and (not seen_name["first_seen"] or timestamp < seen_name["first_seen"]):
                    seen_name["first_seen"] = timestamp
                if timestamp and (not seen_name["last_seen"] or timestamp > seen_name["last_seen"]):
                    seen_name["last_seen"] = timestamp
            if event_type == "account_search":
                global_account["searches"] += 1
            elif event_type == "raid_readiness_check":
                global_account["readiness_checks"] += 1
            elif event_type == "guild_readiness_opened":
                global_account["guild_readiness_opens"] += 1
            elif event_type == "account_present":
                global_account["saved_account_presence_events"] += 1
            elif event_type == "account_refresh":
                global_account["refreshes"] += 1

    visitor_rows = []
    for visitor in visitors.values():
        visitor["session_count"] = len(visitor["sessions"])
        visitor["sessions"] = sorted(visitor["sessions"].values(), key=lambda row: row.get("started_at") or row.get("last_activity_at") or "")
        for account in visitor["accounts"].values():
            account["account_names"] = sorted(account["account_names"].values(), key=lambda row: row.get("first_seen") or "")
        visitor["accounts"] = sorted(visitor["accounts"].values(), key=lambda row: row.get("last_seen") or "", reverse=True)
        visitor_rows.append(visitor)
    visitor_rows.sort(key=lambda row: row.get("last_seen") or "", reverse=True)

    global_rows = []
    for account in global_accounts.values():
        account["account_names"] = sorted(account["account_names"].values(), key=lambda row: row.get("first_seen") or "")
        account["visitor_ids"] = sorted(account["visitor_ids"])
        account["unique_visitors"] = len(account["visitor_ids"])
        global_rows.append(account)
    global_rows.sort(key=lambda row: (row["readiness_checks"], row["searches"]), reverse=True)

    sessions_total = sum(visitor["session_count"] for visitor in visitor_rows)
    summary = {
        "event_count": len(events),
        "visitor_count": len(visitor_rows),
        "session_count": sessions_total,
        "unique_ally_codes": len(global_rows),
        "site_entries": counts["site_entry"],
        "account_searches": counts["account_search"],
        "account_saves": counts["account_saved"],
        "account_selections": counts["account_selected"],
        "saved_account_presence_events": counts["account_present"],
        "readiness_checks": counts["raid_readiness_check"],
        "guild_readiness_opens": counts["guild_readiness_opened"],
        "account_refreshes": counts["account_refresh"],
    }
    return {"summary": summary, "visitors": visitor_rows, "accounts": global_rows}


def main() -> int:
    args = parse_args()
    source = args.input
    if not source.is_file():
        print(f"No activity log exists yet: {source}")
        return 2

    try:
        events, skipped = read_events(source)
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"Could not read the activity log safely: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    grouped = aggregate(events)
    export = {
        "schema_version": 1,
        "generated_at_utc": generated_at,
        "privacy": {
            "ip_addresses_collected": False,
            "browser_fingerprinting_used": False,
            "visitor_identity": "random signed first-party cookie; SHA-256 digest stored in the event log",
            "analytics_is_opt_in": True,
        },
        "summary": grouped["summary"],
        "visitors": grouped["visitors"],
        "accounts": grouped["accounts"],
        "events": events,
        "export_warnings": {"malformed_or_unrecognized_lines_skipped": skipped},
    }

    output_dir = args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    if output_dir.resolve() == DEFAULT_OUTPUT_DIR.resolve():
        try:
            os.chmod(output_dir, 0o700)
        except OSError:
            pass
    filename = "raidhub_activity_export_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".json"
    output_path = output_dir / filename
    temp_path = output_dir / ("." + filename + ".tmp")
    previous_umask = os.umask(0o077)
    try:
        with temp_path.open("x", encoding="utf-8") as target:
            json.dump(export, target, ensure_ascii=False, indent=2)
            target.write("\n")
            target.flush()
            os.fsync(target.fileno())
    finally:
        os.umask(previous_umask)
    try:
        os.chmod(temp_path, 0o600)
    except OSError:
        # Some host-mounted filesystems don't expose POSIX permission bits;
        # their folder ACLs must be restricted on the host instead.
        pass
    os.replace(temp_path, output_path)

    print(f"Export created: {output_path}")
    print(f"Events: {len(events)} | Visitors: {export['summary']['visitor_count']} | Ally Codes: {export['summary']['unique_ally_codes']}")
    print("The original activity.jsonl file was not modified or deleted.")
    if skipped:
        print(f"Warning: skipped {skipped} malformed or unrecognized log lines.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
