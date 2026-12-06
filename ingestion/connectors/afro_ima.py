"""Connecteur AFRO / Index Medicus Africain via Global Health Library (GHL).

Les portails régionaux GHL (AFRO) exposent OAI-PMH pour les notices LILACS-like.
Endpoint type : http://portals.globalhealthlibrary.org/AFRO/oai (à confirmer lors
du déploiement — configuration via harvest_config de la table `source`).
"""
import re
from datetime import datetime
from typing import Iterator

from connectors.base import Connector, HttpMixin, RawRecord
from connectors.oai_pmh import OaiPmhClient, oai_dc_fields


class AfroImaConnector(HttpMixin, Connector):
    name = "afro_ima"
    protocol = "oai_pmh"

    def __init__(self, base_url: str, metadata_prefix: str = "oai_dc") -> None:
        super().__init__(base_url)
        self.metadata_prefix = metadata_prefix

    def fetch(self, since: datetime | None = None) -> Iterator[RawRecord]:
        client = OaiPmhClient(self.base_url, metadata_prefix=self.metadata_prefix,
                              user_agent=self.USER_AGENT,
                              request_interval=self.REQUEST_INTERVAL)
        from_ = since.strftime("%Y-%m-%d") if since else None
        for record in client.list_records(from_=from_):
            raw = oai_dc_fields(record)
            if raw.get("status") == "deleted" or not raw.get("titles"):
                continue
            yield self._to_record(raw)

    def _to_record(self, raw: dict) -> RawRecord:
        doi = None
        pmid = None
        for ident in raw.get("identifiers_raw") or []:
            if "doi.org/" in ident:
                doi = ident.split("doi.org/", 1)[1]
            elif re.fullmatch(r"\d{6,9}", ident.strip()):
                pmid = ident.strip()
        pub_date = (raw.get("dates") or [None])[0]
        pub_year = int(pub_date[:4]) if pub_date and pub_date[:4].isdigit() else None

        return RawRecord(
            source=self.name,
            title=(raw.get("titles") or [""])[0].strip(),
            language=((raw.get("languages") or ["en"])[0][:2].lower()),
            doi=doi, pmid=pmid,
            local_ids={"oai_identifier": raw.get("identifier")},
            abstract=(raw.get("descriptions") or [None])[0],
            authors=[{"full_name": c.strip()} for c in raw.get("creators") or []],
            keywords=list(raw.get("subjects") or []),
            journal_title=(raw.get("sources") or [None])[0],
            publisher=(raw.get("publishers") or [None])[0],
            pub_year=pub_year,
            pub_date=pub_date,
            license="index_only",
            provenance={"source": self.name, "url": self.base_url,
                        "oai_identifier": raw.get("identifier"),
                        "harvested_at": self.now_iso()},
        )
