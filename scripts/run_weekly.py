"""Scheduled entry point: run the pipeline once and exit.

Replit: Deployments -> Scheduled -> command `python scripts/run_weekly.py`,
cron `0 6 * * 1` Europe/Brussels (every Monday). The digest is fortnightly,
so on the off weeks the script exits without running: it runs only when the
number of days since RUN_ANCHOR (a Monday) is a multiple of 14.
`--force` runs regardless (used by the "Run now" button and for tests).
Exit code 1 on failure so the deployment shows it as failed.
"""
import os
import sys
from datetime import date
from pathlib import Path

RUN_ANCHOR = date.fromisoformat(os.getenv("RUN_ANCHOR", "2027-01-05"))
RUN_EVERY_DAYS = int(os.getenv("RUN_EVERY_DAYS", "14"))


def is_run_day(today: date | None = None) -> bool:
    today = today or date.today()
    return (today - RUN_ANCHOR).days % RUN_EVERY_DAYS == 0

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, pipeline  # noqa: E402


def main() -> int:
    if "--force" not in sys.argv and not is_run_day():
        print(f"off week: next run day is in {RUN_EVERY_DAYS - (date.today() - RUN_ANCHOR).days % RUN_EVERY_DAYS} days; nothing to do")
        return 0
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
