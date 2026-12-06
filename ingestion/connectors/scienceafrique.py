"""Connecteur scienceafrique.org (ressources documentaires).

La page est un annuaire de liens vers revues et catalogues. On indexe les
métadonnées des revues pointées (titre, URL, description) pour découvrir de
nouvelles sources d'ingestion — jamais le contenu des sites tiers.
"""
import re
from datetime import datetime
from typing import Iterator

from connectors.base import Connector, HttpMixin, RawRecord

RESOURCES_URL = "https://www.scienceafrique.org/ressources-documentaires/"


class ScienceAfriqueConnector(HttpMixin, Connector):
    name = "scienceafrique"
    protocol = "crawler"

    def fetch(self, since: datetime | None = None) -> Iterator[RawRecord]:
        html = self.get(RESOURCES_URL).text
        for title, url in self._extract_links(html):
            yield RawRecord(
                source=self.name,
                title=title,
                language="fr",
                article_type="other",
                fulltext_url=url,
                local_ids={"resource_url": url},
                license="link_only",
                provenance={"source": self.name, "url": RESOURCES_URL,
                            "harvested_at": self.now_iso()},
            )

    @staticmethod
    def _extract_links(html: str) -> list[tuple[str, str]]:
        links = re.findall(
            r'<a[^>]+href="(https?://[^"]+)"[^>]*>([^<]{4,120})</a>', html)
        seen, out = set(), []
        for url, title in links:
            title = title.strip()
            if url not in seen and "scienceafrique.org" not in url:
                seen.add(url)
                out.append((title, url))
        return out
