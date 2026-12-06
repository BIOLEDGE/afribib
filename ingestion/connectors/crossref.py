"""Connecteur Crossref — enrichissement DOI (dates, ISSN, licence, financement).

Politeness : header Mailto obligatoire (pool rapide Crossref), 1 req/s.
"""
import httpx
from typing import Iterator

from connectors.base import Connector, HttpMixin, RawRecord

CROSSREF_API = "https://api.crossref.org/works"


class CrossrefConnector(HttpMixin, Connector):
    name = "crossref"
    protocol = "api"

    def __init__(self, mailto: str = "contact@afribib.example") -> None:
        super().__init__(CROSSREF_API)
        self.client.headers["Mailto"] = mailto

    def fetch_by_doi(self, doi: str) -> RawRecord | None:
        try:
            resp = self._client.get(f"{CROSSREF_API}/{doi}")
            resp.raise_for_status()
        except httpx.HTTPError:
            return None
        msg = resp.json().get("message", {})
        return self._to_record(msg)

    def fetch(self, since: datetime | None = None) -> Iterator[RawRecord]:
        raise NotImplementedError("Crossref est interrogé à la demande par DOI")

    def _to_record(self, msg: dict) -> RawRecord:
        date_parts = (msg.get("issued", {}).get("date-parts") or [[None]])[0]
        pub_year = date_parts[0]
        license_code = None
        for lic in msg.get("license") or []:
            url = lic.get("URL", "")
            if "creativecommons.org" in url:
                license_code = "CC-" + url.split("creativecommons.org/licenses/")[-1].strip("/").upper()
                break
        return RawRecord(
            source=self.name,
            title=(msg.get("title") or [""])[0],
            language=(msg.get("language") or "en")[:2],
            doi=msg.get("DOI"),
            authors=[{"full_name": f"{a.get('given', '')} {a.get('family', '')}".strip()}
                     for a in msg.get("author") or []],
            journal_title=(msg.get("container-title") or [None])[0],
            issn=(msg.get("ISSN") or [None])[0],
            publisher=msg.get("publisher"),
            volume=msg.get("volume"),
            fascicule=msg.get("issue"),
            first_page=msg.get("page", "").split("-")[0] or None,
            last_page=msg.get("page", "").split("-")[-1] or None,
            pub_year=pub_year,
            pub_date="-".join(str(p) for p in date_parts if p) if pub_year else None,
            license=license_code,
            fulltext_url=msg.get("URL"),
            provenance={"source": self.name, "url": msg.get("URL"),
                        "harvested_at": self.now_iso()},
        )
