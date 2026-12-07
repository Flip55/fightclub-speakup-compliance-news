"""Discover the Webflow site, its collections and their fields, and print the
values to put in Replit Secrets, config/webflow_fields.yaml and
config/categories.yaml.

    python scripts/webflow_fields.py            # list sites + collections, then fields
    python scripts/webflow_fields.py --write    # also write the category IDs into categories.yaml

Needs WEBFLOW_API_TOKEN. WEBFLOW_SITE_ID and the collection IDs are optional:
when missing, the script lists what it finds and guesses by name
(News items / Digests / Blog categories / Authors).
"""
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import CONFIG_DIR, settings  # noqa: E402
from app.webflow import WebflowClient  # noqa: E402

GUESS = {
    "items": ("news item", "news-item", "compliance news item"),
    "digests": ("digest",),
    "categories": ("blog categor", "categor"),
    "authors": ("author", "editor", "team"),
}


def pick(collections, needles):
    for c in collections:
        name = (c.get("displayName") or c.get("slug") or "").lower()
        if any(n in name for n in needles):
            return c
    return None


def main(write: bool = False) -> None:
    wf = WebflowClient()
    if not wf.token:
        print("WEBFLOW_API_TOKEN is not set"); return

    sites = wf._call("GET", "/sites").get("sites", [])
    print("== Sites this token can see")
    for s in sites:
        print(f"   {s.get('id')}  {s.get('displayName')}  ({s.get('shortName')})")
    site_id = settings.webflow_site_id or (sites[0]["id"] if len(sites) == 1 else "")
    if not site_id:
        print("\nSet WEBFLOW_SITE_ID to one of the ids above and re-run."); return
    print(f"\nWEBFLOW_SITE_ID={site_id}")

    cols = wf._call("GET", f"/sites/{site_id}/collections").get("collections", [])
    print("\n== Collections")
    for c in cols:
        print(f"   {c.get('id')}  {c.get('displayName')}  (slug {c.get('slug')})")

    chosen = {
        "items": settings.webflow_collection_items or (pick(cols, GUESS["items"]) or {}).get("id", ""),
        "digests": settings.webflow_collection_digests or (pick(cols, GUESS["digests"]) or {}).get("id", ""),
        "categories": settings.webflow_collection_categories or (pick(cols, GUESS["categories"]) or {}).get("id", ""),
        "authors": (pick(cols, GUESS["authors"]) or {}).get("id", ""),
    }
    print("\n== Secrets to set (check the guesses against the list above)")
    print(f"WEBFLOW_COLLECTION_ITEMS={chosen['items']}")
    print(f"WEBFLOW_COLLECTION_DIGESTS={chosen['digests']}")
    print(f"WEBFLOW_COLLECTION_CATEGORIES={chosen['categories']}")

    for label in ("items", "digests", "categories", "authors"):
        cid = chosen[label]
        if not cid:
            print(f"\n== {label}: not found"); continue
        col = wf.get_collection(cid)
        print(f"\n== {label}: {col.get('displayName')} ({cid}) — field slugs:")
        for f in col.get("fields", []):
            req = "required" if f.get("isRequired") else ""
            print(f"   {f.get('slug'):32} {f.get('type'):16} {req}")
        if label in ("categories", "authors"):
            items = wf.list_items(cid)
            print("   items:")
            for it in items:
                print(f"   - {it.get('id')}  {it.get('fieldData', {}).get('name')}  (slug {it.get('fieldData', {}).get('slug')})")
            if label == "authors":
                print("   -> put Jasmin's item id in WEBFLOW_AUTHOR_ITEM_ID")
            if label == "categories" and write:
                path = CONFIG_DIR / "categories.yaml"
                data = yaml.safe_load(path.read_text())
                by_name = {(it.get("fieldData", {}).get("name") or "").strip().lower(): it.get("id") for it in items}
                by_slug = {(it.get("fieldData", {}).get("slug") or "").strip().lower(): it.get("id") for it in items}
                hits = 0
                for cat in data["categories"]:
                    wid = by_name.get(cat["name"].lower()) or by_slug.get(cat["slug"].lower())
                    if wid:
                        cat["webflow_id"] = wid; hits += 1
                path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
                print(f"   wrote {hits}/{len(data['categories'])} category ids to config/categories.yaml")

    print("\nNext: compare the field slugs above with config/webflow_fields.yaml and adjust the right-hand side.")


if __name__ == "__main__":
    main(write="--write" in sys.argv)
