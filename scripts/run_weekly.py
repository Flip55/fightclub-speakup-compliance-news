"""Scheduled entry point: run the pipeline once and exit.

Replit: Deployments -> Scheduled -> command `python scripts/run_weekly.py`,
schedule e.g. Monday 06:00 Europe/Brussels. Exit code 1 on failure so the
deployment shows it as failed.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, pipeline  # noqa: E402


def main() -> int:
    conn = db.connect()
    try:
        digest_id = pipeline.run_digest(conn)
    except Exception as e:  # noqa: BLE001
        print(f"run failed: {e}", file=sys.stderr)
        return 1
    run = db.list_runs(conn, 1)[0]
    print(f"digest {digest_id} created; run {run['id']} {run['status']}")
    print(run["log"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
