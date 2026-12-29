"""Webflow Data API v2 client, limited to what the digest needs:

- create News items and a Digest as *draft* CMS items (WEBFLOW_PUSH_AS_DRAFT=false
  pushes them staged instead, for template work in the Designer, which hides drafts
  in multi-reference lists; staged items go live on the next full site publish)
- publish: first clear the draft flag, then publish the items
- update them
- publish items (separate, explicit step)

Field slugs are mapped in config/webflow_fields.yaml so the Webflow build can
name fields however it likes.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from . import http
from .config import CONFIG_DIR, load_categories, settings

BASE = "https://api.webflow.com/v2"


def slugify(s: str, max_len: int = 80) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    if len(s) > max_len:
        s = s[:max_len].rsplit("-", 1)[0]  # cut on a word boundary
    return s or "item"


TAKE_HEADING = re.compile(r"^\s*what it means for (your|a) speak-?up program(me)?\s*[:.]?\s*$", re.I)


def clean_take(take: str) -> str:
    """Drop a leading 'What it means for your speak-up programme' line; the
    page template renders that heading itself."""
    lines = [l for l in (take or "").split("\n")]
    while lines and (not lines[0].strip() or TAKE_HEADING.match(lines[0])):
        lines.pop(0)
    return "\n".join(lines).strip()


def week_monday(week_label: str) -> str | None:
    """'2026-week-49' -> '2026-11-30' (the Monday of that ISO week)."""
    m = re.match(r"(\d{4})-week-(\d{1,2})$", week_label or "")
    if not m:
        return None
    from datetime import date
    return date.fromisocalendar(int(m.group(1)), int(m.group(2)), 1).isoformat()


def load_field_map(path: Path | None = None) -> dict:
    p = path or CONFIG_DIR / "webflow_fields.yaml"
    return yaml.safe_load(p.read_text()) if p.exists() else {}


class WebflowClient:
    def __init__(self, token: str | None = None, field_map: dict | None = None, request=http.request):
        self.token = token or settings.webflow_api_token
        self.fields = field_map or load_field_map()
        self._request = request

    # --- low level -----------------------------------------------------------
    def _call(self, method: str, path: str, body=None):
        if not self.token:
            raise RuntimeError("WEBFLOW_API_TOKEN is not set")
        resp = self._request(
            method, f"{BASE}{path}",
            headers={"Authorization": f"Bearer {self.token}", "Accept": "application/json"},
            json_body=body, timeout=30,
        )
        return resp.json() if resp.body else {}

    def get_collection(self, collection_id: str) -> dict:
        return self._call("GET", f"/collections/{collection_id}")

    def list_items(self, collection_id: str, limit: int = 100) -> list[dict]:
        return self._call("GET", f"/collections/{collection_id}/items?limit={limit}").get("items", [])

    def create_item(self, collection_id: str, field_data: dict, is_draft: bool = False) -> dict:
        body = {"isArchived": False, "isDraft": is_draft, "fieldData": field_data}
        return self._call("POST", f"/collections/{collection_id}/items", body)

    def update_item(self, collection_id: str, item_id: str, field_data: dict, is_draft: bool = False) -> dict:
        body = {"isArchived": False, "isDraft": is_draft, "fieldData": field_data}
        return self._call("PATCH", f"/collections/{collection_id}/items/{item_id}", body)

    def publish_items(self, collection_id: str, item_ids: list[str]) -> dict:
        return self._call("POST", f"/collections/{collection_id}/items/publish", {"itemIds": item_ids})

    # --- mapping ----------------------------------------------------------------
    def _map(self, kind: str, data: dict) -> dict:
        """Translate our field names to Webflow slugs using the field map.
        Unmapped fields are dropped, so a missing Webflow field never breaks a push."""
        mapping = self.fields.get(kind, {})
        out = {}
        for ours, theirs in mapping.items():
            if theirs and ours in data and data[ours] not in (None, ""):
                out[theirs] = data[ours]
        return out

    @staticmethod
    def category_webflow_id(slug: str) -> str:
        for c in load_categories():
            if c["slug"] == slug:
                return c.get("webflow_id") or ""
        return ""

    def item_field_data(self, item: dict, digest_label: str) -> dict:
        take = clean_take(item.get("take", ""))
        take_html = "".join(f"<p>{p.strip()}</p>" for p in take.split("\n") if p.strip())
        data = {
            "name": item["headline"],
            "slug": slugify(f"{digest_label}-{item['headline']}"),
            "summary": item.get("summary", ""),
            "take": take_html or take,
            "source_name": item.get("source_name", ""),
            "source_url": item.get("source_url", ""),
            "source_date": item.get("source_date"),
            "primary_source": item.get("primary_source") or "",
            "related_page_url": item.get("related_page_url", ""),
            "region": item.get("region", ""),
            "category": self.category_webflow_id(item.get("category_slug", "")),
        }
        return self._map("item", data)

    def digest_field_data(self, digest: dict, item_webflow_ids: list[str], intro: str = "") -> dict:
        data = {
            "name": digest.get("title") or digest["week_label"],
            "slug": digest.get("slug") or digest["week_label"],
            "intro": intro,
            "week_date": digest.get("week_date") or week_monday(digest["week_label"]),
            "items": item_webflow_ids,
            "author": settings.webflow_author_item_id,
        }
        return self._map("digest", data)

    # --- high level -------------------------------------------------------------
    def push_digest(self, digest: dict, items: list[dict], intro: str = "") -> dict:
        """Create or update all kept items and the digest as staged (unpublished) items.
        Returns {'digest_id': ..., 'item_ids': {our_id: webflow_id}}."""
        col_items = settings.webflow_collection_items
        col_digests = settings.webflow_collection_digests
        draft = settings.webflow_push_as_draft
        item_ids: dict[int, str] = {}
        for it in items:
            fd = self.item_field_data(it, digest["week_label"])
            if it.get("webflow_item_id"):
                res = self.update_item(col_items, it["webflow_item_id"], fd, is_draft=draft)
            else:
                res = self.create_item(col_items, fd, is_draft=draft)
            item_ids[it["id"]] = res.get("id", it.get("webflow_item_id", ""))

        dfd = self.digest_field_data(digest, list(item_ids.values()), intro)
        if digest.get("webflow_item_id"):
            dres = self.update_item(col_digests, digest["webflow_item_id"], dfd, is_draft=draft)
        else:
            dres = self.create_item(col_digests, dfd, is_draft=draft)
        return {"digest_id": dres.get("id", digest.get("webflow_item_id", "")), "item_ids": item_ids}

    def set_draft(self, collection_id: str, item_id: str, is_draft: bool) -> dict:
        """Flip only the draft flag; fieldData untouched."""
        return self._call("PATCH", f"/collections/{collection_id}/items/{item_id}", {"isArchived": False, "isDraft": is_draft})

    def publish_digest(self, digest_webflow_id: str, item_webflow_ids: list[str]) -> None:
        """Un-draft, then publish items and digest. Draft items cannot be published."""
        for iid in item_webflow_ids:
            self.set_draft(settings.webflow_collection_items, iid, False)
        self.set_draft(settings.webflow_collection_digests, digest_webflow_id, False)
        if item_webflow_ids:
            self.publish_items(settings.webflow_collection_items, item_webflow_ids)
        self.publish_items(settings.webflow_collection_digests, [digest_webflow_id])
