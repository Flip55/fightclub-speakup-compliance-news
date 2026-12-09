"""Review web app (Starlette).

One shared password. Pages:
  /                      -> latest digest
  /digests, /digests/{id}
  /items/{id}            -> edit one item
  /runs, /runs/{id}      -> run logs
Actions (POST):
  /run                   -> run the pipeline now (background thread)
  /items/{id}            -> save edits
  /items/{id}/status     -> keep | drop
  /items/{id}/move       -> up | down
  /items/{id}/recheck    -> re-run the LLM check on the edited text
  /digests/{id}/push     -> create/update drafts in Webflow
  /digests/{id}/publish  -> publish the pushed items
"""
from __future__ import annotations

import json
import secrets
import threading
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Route
from starlette.templating import Jinja2Templates

from . import db, llm, pipeline
from .checks import hard_failures, rule_check
from .config import load_categories, settings
from .webflow import WebflowClient

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
_conn = None
_run_lock = threading.Lock()
_run_state = {"running": False, "last_error": None}


def conn():
    global _conn
    ready = getattr(_conn, "ensure_ready", None)  # PostgreSQL only; SQLite has no server timeouts
    if _conn is None or (ready and not ready()):
        _conn = db.connect()
    return _conn


def flash(request: Request, msg: str, kind: str = "ok") -> None:
    request.session.setdefault("flash", []).append({"msg": msg, "kind": kind})


def render(request: Request, name: str, **ctx):
    msgs = request.session.pop("flash", [])
    return templates.TemplateResponse(request, name, {"request": request, "flash": msgs, "settings": settings,
                                                      "running": _run_state["running"], **ctx})


def logged_in(request: Request) -> bool:
    return bool(request.session.get("auth"))


def require_login(handler):
    async def wrapped(request: Request):
        if not logged_in(request):
            return RedirectResponse("/login", status_code=303)
        return await handler(request)
    return wrapped


# ---- auth -------------------------------------------------------------------

async def login(request: Request):
    if request.method == "POST":
        form = await request.form()
        if settings.app_password and secrets.compare_digest(str(form.get("password", "")), settings.app_password):
            request.session["auth"] = True
            return RedirectResponse("/", status_code=303)
        flash(request, "Wrong password", "err")
    return render(request, "login.html")


async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


# ---- digests ----------------------------------------------------------------

@require_login
async def home(request: Request):
    d = db.latest_digest(conn())
    if not d:
        return render(request, "empty.html")
    return RedirectResponse(f"/digests/{d['id']}", status_code=303)


@require_login
async def digests(request: Request):
    rows = [db.row_to_dict(r) for r in db.list_digests(conn())]
    return render(request, "digests.html", digests=rows)


def _digest_context(digest_id: int) -> dict | None:
    c = conn()
    d = db.get_digest(c, digest_id)
    if not d:
        return None
    items = [db.row_to_dict(r) for r in db.items_for_digest(c, digest_id)]
    cats = {x["slug"]: x["name"] for x in load_categories()}
    for it in items:
        it["category_name"] = cats.get(it["category_slug"], "")
        it["rules"] = rule_check(it)
    kept = [i for i in items if i["status"] == "kept"]
    return {
        "digest": db.row_to_dict(d),
        "items": items,
        "kept_count": len(kept),
        "max_items": settings.max_items_per_digest,
        "push_blockers": [f"'{i['headline'][:40]}': {m}" for i in kept for m in hard_failures(i)],
        "webflow_ok": settings.webflow_configured(),
    }


@require_login
async def digest_view(request: Request):
    ctx = _digest_context(int(request.path_params["id"]))
    if not ctx:
        return RedirectResponse("/digests", status_code=303)
    return render(request, "digest.html", **ctx)


@require_login
async def digest_push(request: Request):
    c = conn()
    digest_id = int(request.path_params["id"])
    ctx = _digest_context(digest_id)
    if not ctx:
        return RedirectResponse("/digests", status_code=303)
    kept = [i for i in ctx["items"] if i["status"] == "kept"]
    if not kept:
        flash(request, "Keep at least one item before pushing", "err")
    elif len(kept) > settings.max_items_per_digest:
        flash(request, f"At most {settings.max_items_per_digest} items per digest", "err")
    elif ctx["push_blockers"]:
        flash(request, "Fix the blocking issues first: " + "; ".join(ctx["push_blockers"]), "err")
    elif not settings.webflow_configured():
        flash(request, "Webflow is not configured (token / collection IDs missing)", "err")
    else:
        try:
            form = await request.form()
            intro = str(form.get("intro", ctx["digest"].get("intro", "")))
            db.update_digest(c, digest_id, intro=intro)
            digest = dict(ctx["digest"])
            clash = c.execute(
                "SELECT id FROM digests WHERE week_label = ? AND id != ? AND webflow_item_id IS NOT NULL",
                (digest["week_label"], digest_id),
            ).fetchone()
            digest["slug"] = f"{digest['week_label']}-{digest_id}" if clash else digest["week_label"]
            res = WebflowClient().push_digest(digest, kept, intro)
            for our_id, wf_id in res["item_ids"].items():
                db.update_item(c, our_id, webflow_item_id=wf_id)
            db.update_digest(c, digest_id, status="pushed", webflow_item_id=res["digest_id"], pushed_at=db.now_iso())
            flash(request, f"Pushed {len(kept)} items and the digest to Webflow as drafts. Review, then publish from here.")
        except Exception as e:  # noqa: BLE001
            flash(request, f"Push failed: {e}", "err")
    return RedirectResponse(f"/digests/{digest_id}", status_code=303)


@require_login
async def digest_publish(request: Request):
    c = conn()
    digest_id = int(request.path_params["id"])
    d = db.get_digest(c, digest_id)
    if not d or d["status"] == "draft" or not d["webflow_item_id"]:
        flash(request, "Push to Webflow first", "err")
        return RedirectResponse(f"/digests/{digest_id}", status_code=303)
    kept = [db.row_to_dict(r) for r in db.kept_items(c, digest_id)]
    try:
        WebflowClient().publish_digest(d["webflow_item_id"], [i["webflow_item_id"] for i in kept if i.get("webflow_item_id")])
        db.update_digest(c, digest_id, status="published", published_at=db.now_iso())
        flash(request, "Published. Edits from now on happen in Webflow.")
    except Exception as e:  # noqa: BLE001
        flash(request, f"Publish failed: {e}", "err")
    return RedirectResponse(f"/digests/{digest_id}", status_code=303)


# ---- items ------------------------------------------------------------------

@require_login
async def item_view(request: Request):
    c = conn()
    it = db.get_item(c, int(request.path_params["id"]))
    if not it:
        return RedirectResponse("/", status_code=303)
    item = db.row_to_dict(it)
    if request.method == "POST":
        form = await request.form()
        fields = {k: str(form.get(k, "")).strip() for k in
                  ("headline", "summary", "take", "source_name", "source_url", "source_date",
                   "primary_source", "category_slug", "related_page_url", "region")}
        fields["source_date"] = fields["source_date"] or None
        fields["primary_source"] = fields["primary_source"] or None
        db.update_item(c, item["id"], **fields)
        flash(request, "Saved")
        if form.get("action") == "save_keep":
            db.update_item(c, item["id"], status="kept")
            return RedirectResponse(f"/digests/{item['digest_id']}", status_code=303)
        return RedirectResponse(f"/items/{item['id']}", status_code=303)
    item["rules"] = rule_check(item)
    arts = [db.row_to_dict(a) for a in db.get_articles(c, item["article_ids"])]
    return render(request, "item.html", item=item, articles=arts, categories=load_categories())


@require_login
async def item_status(request: Request):
    c = conn()
    form = await request.form()
    it = db.get_item(c, int(request.path_params["id"]))
    status = str(form.get("status", ""))
    if it and status in ("kept", "dropped", "candidate"):
        db.update_item(c, it["id"], status=status)
    return RedirectResponse(f"/digests/{it['digest_id']}" if it else "/", status_code=303)


@require_login
async def item_move(request: Request):
    c = conn()
    form = await request.form()
    it = db.get_item(c, int(request.path_params["id"]))
    if it:
        items = list(db.items_for_digest(c, it["digest_id"]))
        idx = next(i for i, r in enumerate(items) if r["id"] == it["id"])
        j = idx - 1 if form.get("dir") == "up" else idx + 1
        if 0 <= j < len(items):
            a, b = items[idx], items[j]
            db.update_item(c, a["id"], position=b["position"] if b["position"] != a["position"] else j + 1)
            db.update_item(c, b["id"], position=a["position"] if b["position"] != a["position"] else idx + 1)
    return RedirectResponse(f"/digests/{it['digest_id']}" if it else "/", status_code=303)


@require_login
async def item_recheck(request: Request):
    c = conn()
    it = db.get_item(c, int(request.path_params["id"]))
    if it:
        item = db.row_to_dict(it)
        text = "\n\n".join(a["text"] for a in db.get_articles(c, item["article_ids"]) if a["text"])
        try:
            chk = llm.check_item(item["headline"], item["summary"], item["take"], text or "(no article text)")
            rules = rule_check(item)
            chk["rules"] = {"hard": [m for _, m in rules["hard"]], "soft": [m for _, m in rules["soft"]]}
            db.update_item(c, item["id"], check_result=chk)
            flash(request, "Checks re-run" + ("" if chk.get("pass") else f": {len(chk.get('issues', []))} issue(s)"))
        except Exception as e:  # noqa: BLE001
            flash(request, f"Check failed: {e}", "err")
    return RedirectResponse(f"/items/{it['id']}" if it else "/", status_code=303)


# ---- runs -------------------------------------------------------------------

def _run_in_background():
    with _run_lock:
        _run_state["running"] = True
        _run_state["last_error"] = None
        try:
            pipeline.run_digest(db.connect())
        except Exception as e:  # noqa: BLE001
            _run_state["last_error"] = str(e)
        finally:
            _run_state["running"] = False


@require_login
async def run_now(request: Request):
    if _run_state["running"]:
        flash(request, "A run is already in progress", "err")
    else:
        threading.Thread(target=_run_in_background, daemon=True).start()
        flash(request, "Run started. Refresh the runs page in a few minutes.")
    return RedirectResponse("/runs", status_code=303)


@require_login
async def runs(request: Request):
    rows = [db.row_to_dict(r) for r in db.list_runs(conn())]
    return render(request, "runs.html", runs=rows, last_error=_run_state["last_error"])


@require_login
async def run_view(request: Request):
    r = db.get_run(conn(), int(request.path_params["id"]))
    if not r:
        return RedirectResponse("/runs", status_code=303)
    arts = [db.row_to_dict(a) for a in db.articles_for_run(conn(), r["id"])]
    return render(request, "run.html", run=db.row_to_dict(r), articles=arts)


async def health(request: Request):
    return JSONResponse({"ok": True, "running": _run_state["running"]})


routes = [
    Route("/login", login, methods=["GET", "POST"]),
    Route("/logout", logout, methods=["POST", "GET"]),
    Route("/", home),
    Route("/digests", digests),
    Route("/digests/{id:int}", digest_view),
    Route("/digests/{id:int}/push", digest_push, methods=["POST"]),
    Route("/digests/{id:int}/publish", digest_publish, methods=["POST"]),
    Route("/items/{id:int}", item_view, methods=["GET", "POST"]),
    Route("/items/{id:int}/status", item_status, methods=["POST"]),
    Route("/items/{id:int}/move", item_move, methods=["POST"]),
    Route("/items/{id:int}/recheck", item_recheck, methods=["POST"]),
    Route("/run", run_now, methods=["POST"]),
    Route("/runs", runs),
    Route("/runs/{id:int}", run_view),
    Route("/health", health),
]

if not settings.app_secret:
    raise RuntimeError("Set APP_SECRET or SESSION_SECRET before starting the review app")

app = Starlette(routes=routes, middleware=[Middleware(SessionMiddleware, secret_key=settings.app_secret, https_only=False)])
