"""Print the Webflow site, collection ids and field slugs needed to fill in
config/webflow_fields.yaml and config/categories.yaml.

    python scripts/webflow_fields.py           # read-only: print everything
    python scripts/webflow_fields.py --write   # also fill category webflow_ids

Collection ids come from the WEBFLOW_* settings when set; otherwise the
collections are guessed by name on the site. Only GET requests are sent to
Webflow; nothing is created, changed or published there.
"""
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import CONFIG_DIR, settings  # noqa: E402
from app.webflow import WebflowClient  # noqa: E402

# label -> (configured id, display names to guess from, setting name)
COLLECTIONS = {
    "items": (lambda: settings.webflow_collection_items, ["News items"], "WEBFLOW_COLLECTION_ITEMS"),
    "digests": (lambda: settings.webflow_collection_digests, ["Digests"], "WEBFLOW_COLLECTION_DIGESTS"),
    "categories": (lambda: settings.webflow_collection_categories, ["Blog categories", "Categories"],
                   "WEBFLOW_COLLECTION_CATEGORIES"),
    "authors": (lambda: "", ["Authors"], None),
}


def find_site(wf: WebflowClient) -> str:
    if settings.webflow_site_id:
        return settings.webflow_site_id
    sites = wf._call("GET", "/sites").get("sites", [])
    if len(sites) != 1:
        names = ", ".join(f"{s.get('displayName')} ({s.get('id')})" for s in sites) or "none"
        raise SystemExit(f"Set WEBFLOW_SITE_ID; the token can see these sites: {names}")
    return sites[0]["id"]


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def resolve_collections(wf: WebflowClient, site_id: str) -> dict:
    available = wf._call("GET", f"/sites/{site_id}/collections").get("collections", [])
    by_name = {norm(c.get("displayName")): c for c in available}
    out = {}
    for label, (configured, names, setting) in COLLECTIONS.items():
        cid, how = configured(), "configured"
        if not cid:
            match = next((by_name[norm(n)] for n in names if norm(n) in by_name), None)
            cid, how = (match["id"], "guessed") if match else ("", "not found")
        out[label] = (cid, how, setting)
    return out


def write_categories(cat_items: list[dict]) -> None:
    path = CONFIG_DIR / "categories.yaml"
    text = path.read_text()
    lookup = {}
    for it in cat_items:
        fd = it.get("fieldData", {})
        lookup[norm(fd.get("slug"))] = it["id"]
        lookup[norm(fd.get("name"))] = it["id"]
    pattern = re.compile(r'(- slug: (?P<slug>\S+)\n\s+name: (?P<name>[^\n]+)\n\s+webflow_id: )"[^"\n]*"')
    missing = []

    def repl(m):
        wid = lookup.get(norm(m["slug"])) or lookup.get(norm(m["name"]))
        if not wid:
            missing.append(m["slug"])
            return m.group(0)
        return f'{m.group(1)}"{wid}"'

    path.write_text(pattern.sub(repl, text))
    print(f"\nwrote category ids to {path.relative_to(CONFIG_DIR.parent)}")
    if missing:
        print("   no Webflow category found for: " + ", ".join(missing))


def main() -> None:
    write = "--write" in sys.argv[1:]
    wf = WebflowClient()
    site_id = find_site(wf)
    print(f"WEBFLOW_SITE_ID={site_id}")
    cols = resolve_collections(wf, site_id)
    cat_items = []
    for label, (cid, how, setting) in cols.items():
        if not cid:
            print(f"\n== {label}: no collection found")
            continue
        col = wf.get_collection(cid)
        print(f"\n== {label}: {col.get('displayName')} ({cid}) [{how}]" + (f"  {setting}={cid}" if setting else ""))
        for f in col.get("fields", []):
            print(f"   {f.get('slug'):30} {f.get('type'):15} {'required' if f.get('isRequired') else ''}")
        if label in ("categories", "authors"):
            items = wf.list_items(cid)
            print("   items:")
            for it in items:
                print(f"   - {it.get('id')}  {it.get('fieldData', {}).get('name')}")
            if label == "categories":
                cat_items = items
    if write:
        if not cat_items:
            raise SystemExit("--write: no category items found")
        write_categories(cat_items)


if __name__ == "__main__":
    main(write="--write" in sys.argv)
