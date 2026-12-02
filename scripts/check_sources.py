"""Fetch every source once and print what it returns. Use this to verify the
URLs in config/sources.yaml and to tune keywords.

    python scripts/check_sources.py            # all sources
    python scripts/check_sources.py sec-press  # one source
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import sources as src  # noqa: E402
from app.config import load_sources, settings  # noqa: E402


def main(only: str | None = None) -> None:
    sources, keywords, exclude = load_sources()
    for s in sources:
        if only and s.id != only:
            continue
        print(f"\n== {s.id} ({s.type}, {s.tier}) {s.fetch_url}")
        try:
            entries = src.fetch_source(s)
        except Exception as e:  # noqa: BLE001
            print(f"   FAILED: {type(e).__name__}: {e}")
            continue
        recent = [e for e in entries if src.within_lookback(e["published_at"], settings.lookback_days)]
        matched = [e for e in recent if src.keyword_matches(f"{e['title']} {e['summary']}", keywords)]
        print(f"   {len(entries)} entries, {len(recent)} within {settings.lookback_days} days, {len(matched)} keyword matches")
        for e in (matched or recent)[:5]:
            print(f"   - {e['published_at'] or 'undated'} | {e['source_name']} | {e['title'][:90]}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
