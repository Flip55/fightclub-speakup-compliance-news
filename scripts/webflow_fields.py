"""Print the field slugs of the configured Webflow collections, to fill in
config/webflow_fields.yaml and categories.yaml.

    python scripts/webflow_fields.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402
from app.webflow import WebflowClient  # noqa: E402


def main() -> None:
    wf = WebflowClient()
    for label, cid in [("items", settings.webflow_collection_items), ("digests", settings.webflow_collection_digests),
                       ("categories", settings.webflow_collection_categories)]:
        if not cid:
            print(f"{label}: no collection id configured")
            continue
        col = wf.get_collection(cid)
        print(f"\n== {label}: {col.get('displayName')} ({cid})")
        for f in col.get("fields", []):
            print(f"   {f.get('slug'):30} {f.get('type'):15} {'required' if f.get('isRequired') else ''}")
        if label == "categories":
            print("   items:")
            for it in wf.list_items(cid):
                print(f"   - {it.get('id')}  {it.get('fieldData', {}).get('name')}")


if __name__ == "__main__":
    main()
