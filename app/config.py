"""Configuration: environment variables plus the YAML files in config/."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
PROMPTS_DIR = ROOT / "prompts"


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (Replit uses Secrets, so this is for local runs)."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


_load_dotenv(ROOT / ".env")


@dataclass
class Settings:
    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "")
    anthropic_managed_api_key: str = os.getenv("AI_INTEGRATIONS_ANTHROPIC_API_KEY", "")
    anthropic_managed_base_url: str = os.getenv("AI_INTEGRATIONS_ANTHROPIC_BASE_URL", "")
    anthropic_model: str = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-6")

    webflow_api_token: str = os.getenv("WEBFLOW_API_TOKEN", "")
    webflow_site_id: str = os.getenv("WEBFLOW_SITE_ID", "")
    webflow_collection_digests: str = os.getenv("WEBFLOW_COLLECTION_DIGESTS", "")
    webflow_collection_items: str = os.getenv("WEBFLOW_COLLECTION_ITEMS", "")
    webflow_collection_categories: str = os.getenv("WEBFLOW_COLLECTION_CATEGORIES", "")
    webflow_author_item_id: str = os.getenv("WEBFLOW_AUTHOR_ITEM_ID", "")
    # Push as draft (safe: a full site publish by someone else never takes an
    # unreviewed digest live). Set to "false" only while building templates on
    # staging, because the Designer hides draft items in multi-reference lists.
    webflow_push_as_draft: bool = os.getenv("WEBFLOW_PUSH_AS_DRAFT", "true").lower() not in ("0", "false", "no")

    app_password: str = os.getenv("APP_PASSWORD", "")
    app_secret: str = os.getenv("APP_SECRET") or os.getenv("SESSION_SECRET", "")
    database_url: str = os.getenv("DATABASE_URL", "")
    database_path: str = os.getenv("DATABASE_PATH", "data/digest.db")

    lookback_days: int = int(os.getenv("LOOKBACK_DAYS", "14"))
    candidate_count: int = int(os.getenv("CANDIDATE_COUNT", "8"))
    max_items_per_digest: int = 5  # Webflow nested collection list limit

    @property
    def db_path(self) -> Path:
        p = Path(self.database_path)
        return p if p.is_absolute() else ROOT / p

    def webflow_configured(self) -> bool:
        return bool(self.webflow_api_token and self.webflow_collection_items and self.webflow_collection_digests)


settings = Settings()


@dataclass
class Source:
    id: str
    name: str
    type: str  # rss | google_news | html
    tier: str = "trade"
    region: str = "global"
    language: str = "en"
    url: str = ""
    query: str = ""
    hl: str = "en-GB"
    gl: str = "GB"
    link_pattern: str = ""
    verified: bool = False
    note: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def fetch_url(self) -> str:
        if self.type == "google_news":
            from urllib.parse import quote_plus

            ceid = f"{self.gl}:{self.hl.split('-')[0]}"
            return f"https://news.google.com/rss/search?q={quote_plus(self.query)}&hl={self.hl}&gl={self.gl}&ceid={ceid}"
        return self.url


def load_sources(path: Path | None = None) -> tuple[list[Source], list[str], list[str]]:
    data = yaml.safe_load((path or CONFIG_DIR / "sources.yaml").read_text())
    known = {f for f in Source.__dataclass_fields__ if f != "extra"}
    sources = []
    for raw in data.get("sources", []):
        kwargs = {k: v for k, v in raw.items() if k in known}
        kwargs["extra"] = {k: v for k, v in raw.items() if k not in known}
        sources.append(Source(**kwargs))
    return sources, data.get("keywords", []), data.get("exclude_keywords", [])


def load_categories(path: Path | None = None) -> list[dict]:
    data = yaml.safe_load((path or CONFIG_DIR / "categories.yaml").read_text())
    return data.get("categories", [])


def load_prompt(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text()
