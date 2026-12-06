"""Interface commune des connecteurs d'ingestion AfriBib.

Chaque source implémente `fetch()` qui produit des itérateurs de notices brutes
(dict normalisé `RawRecord`). Les adaptations spécifiques (OAI-PMH, API REST,
scrapping HTML) restent internes au connecteur.
"""
import hashlib
import json
import time
import urllib.robotparser
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterator
from urllib.parse import urlparse

import httpx


@dataclass
class RawRecord:
    """Notice bibliographique normalisée en entrée du pipeline."""
    source: str
    title: str
    language: str = "en"
    doi: str | None = None
    pmid: str | None = None
    local_ids: dict[str, Any] = field(default_factory=dict)
    abstract: str | None = None
    abstract_language: str | None = None
    authors: list[dict[str, Any]] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    journal_title: str | None = None
    issn: str | None = None
    publisher: str | None = None
    volume: str | None = None
    fascicule: str | None = None
    first_page: str | None = None
    last_page: str | None = None
    pub_year: int | None = None
    pub_date: str | None = None
    article_type: str = "original"
    license: str | None = None
    fulltext_url: str | None = None
    countries_iso2: list[str] = field(default_factory=list)
    provenance: dict[str, Any] = field(default_factory=dict)

    def content_hash(self) -> str:
        payload = json.dumps({"t": self.title, "d": self.doi, "y": self.pub_year},
                             sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(payload.encode()).hexdigest()


class HttpMixin:
    """HTTP respectueux : User-Agent identifié, rate-limit, robots.txt vérifié."""

    USER_AGENT = "AfriBibBot/0.1 (+https://afribib.example/bot; contact@afribib.example)"
    REQUEST_INTERVAL = 1.0

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        self._last_request = 0.0
        self._client = httpx.Client(timeout=60.0, follow_redirects=True,
                                    headers={"User-Agent": self.USER_AGENT})
        self._robots_cache: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    def robots_allowed(self, url: str) -> bool:
        parsed = urlparse(url)
        key = f"{parsed.scheme}://{parsed.netloc}"
        if key not in self._robots_cache:
            rp = urllib.robotparser.RobotFileParser()
            rp.set_url(f"{key}/robots.txt")
            try:
                rp.read()
                self._robots_cache[key] = rp
            except Exception:
                self._robots_cache[key] = None
        rp = self._robots_cache[key]
        return True if rp is None else rp.can_fetch(self.USER_AGENT, url)

    def get(self, url: str, **kwargs) -> httpx.Response:
        if not self.robots_allowed(url):
            raise PermissionError(f"robots.txt interdit l'accès à {url}")
        delta = time.time() - self._last_request
        if delta < self.REQUEST_INTERVAL:
            time.sleep(self.REQUEST_INTERVAL - delta)
        self._last_request = time.time()
        resp = self._client.get(url, **kwargs)
        resp.raise_for_status()
        return resp

    def now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()


class Connector(ABC):
    name: str = "base"
    protocol: str = "crawler"

    @abstractmethod
    def fetch(self, since: datetime | None = None) -> Iterator[RawRecord]:
        """Produit les notices nouvelles ou mises à jour depuis `since`."""
