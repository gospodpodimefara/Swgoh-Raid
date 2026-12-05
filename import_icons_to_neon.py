"""Import the existing raid/icons PNG files into Neon PostgreSQL.

Run from the extracted private project copy after setting DATABASE_URL:
    python import_icons_to_neon.py

The source PNG files are read only and are never deleted or changed.
"""
import os
import sys
import time
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent
ICON_DIR = ROOT / "raid" / "icons"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def main():
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        print("ERROR: Set DATABASE_URL to your Neon connection string first.")
        return 2
    if not ICON_DIR.is_dir():
        print(f"ERROR: Icon directory not found: {ICON_DIR}")
        return 2

    files = sorted(path for path in ICON_DIR.glob("*.png") if path.is_file())
    if not files:
        print(f"No PNG files found in {ICON_DIR}")
        return 0

    imported = 0
    skipped = 0
    failed = 0
    print(f"Found {len(files)} PNG files. Connecting to Neon...")

    try:
        with psycopg.connect(database_url, connect_timeout=10, sslmode="require") as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS game_icons (
                    filename TEXT PRIMARY KEY,
                    content_type TEXT NOT NULL DEFAULT 'image/png',
                    content BYTEA NOT NULL,
                    byte_size BIGINT NOT NULL,
                    saved_at BIGINT NOT NULL
                )
            """)

            for index, path in enumerate(files, 1):
                try:
                    content = path.read_bytes()
                    if not content.startswith(PNG_SIGNATURE):
                        skipped += 1
                        print(f"SKIP invalid PNG: {path.name}")
                        continue
                    conn.execute("""
                        INSERT INTO game_icons
                            (filename, content_type, content, byte_size, saved_at)
                        VALUES (%s, 'image/png', %s, %s, %s)
                        ON CONFLICT (filename) DO UPDATE SET
                            content_type=EXCLUDED.content_type,
                            content=EXCLUDED.content,
                            byte_size=EXCLUDED.byte_size,
                            saved_at=EXCLUDED.saved_at
                    """, (path.name, content, len(content), int(time.time())))
                    imported += 1
                except Exception as error:
                    failed += 1
                    print(f"FAILED {path.name}: {error}")

                if index % 100 == 0 or index == len(files):
                    print(f"Processed {index}/{len(files)} files...")

    except Exception as error:
        print(f"ERROR connecting to Neon or writing the icon table: {error}")
        return 1

    print("\nIcon import finished.")
    print(f"Imported/updated: {imported}")
    print(f"Skipped:          {skipped}")
    print(f"Failed:           {failed}")
    print("The original raid/icons files were not modified.")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
