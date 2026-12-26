"""Backfill existing owner event history into Supabase (Stages 2-3).

Reads ``events/owner/events.jsonl`` (run from the project root), seeds the
two accounts from .env if needed, inserts each row into the Postgres
``events`` table (duplicates are skipped via the unique index), and with
``--upload`` also uploads any snapshot/clip files that still exist locally.

Usage (in the venv, after filling .env and running supabase/schema.sql):
    python tools/backfill_supabase.py
    python tools/backfill_supabase.py --upload
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.web.auth import make_user_store  # noqa: E402
from src.web.events_db import PostgresEventWriter  # noqa: E402
from src.web.storage import SupabaseStorageUploader, storage_key_for_local_path  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--events-dir", default="events/owner")
    parser.add_argument("--username", default="owner")
    parser.add_argument("--upload", action="store_true", help="also upload existing snapshot/clip files")
    args = parser.parse_args()

    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except Exception:
        pass

    database_url = os.environ.get("SUPABASE_DATABASE_URL", "").strip()
    if not database_url:
        print("[backfill] SUPABASE_DATABASE_URL is not set in .env", file=sys.stderr)
        return 2

    # Seed users from .env exactly like server.py does (FK target for events).
    from server import _seed_users

    _seed_users(make_user_store(ROOT / "data" / "auth.db", database_url))

    jsonl_path = Path(args.events_dir) / "events.jsonl"
    if not jsonl_path.exists():
        print(f"[backfill] no log found at {jsonl_path}; nothing to do")
        return 0
    rows = []
    for line in jsonl_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue

    # Same bucket prefix the live server uploads under (the events folder name).
    storage_owner = Path(args.events_dir).name or "owner"
    writer = PostgresEventWriter(database_url, username=args.username, storage_owner=storage_owner)
    inserted = skipped = 0
    for row in rows:
        if writer(row):
            inserted += 1
        else:
            skipped += 1
    print(f"[backfill] inserted {inserted}, skipped/duplicate {skipped} of {len(rows)} rows")

    if args.upload:
        supabase_url = os.environ.get("SUPABASE_URL", "").strip()
        service_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
        bucket = os.environ.get("SUPABASE_STORAGE_BUCKET", "event-media").strip() or "event-media"
        if not supabase_url or not service_key:
            print("[backfill] SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY not set; skipping uploads", file=sys.stderr)
            return 1
        uploader = SupabaseStorageUploader(supabase_url, service_key, bucket)
        uploaded = missing = 0
        for row in rows:
            for field in ("snapshot_path", "clip_path"):
                raw = str(row.get(field, "") or "")
                if not raw:
                    continue
                if uploader.upload_file(raw, storage_key_for_local_path(raw, storage_owner)):
                    uploaded += 1
                else:
                    missing += 1
        print(f"[backfill] uploaded {uploaded}, missing/failed {missing}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
