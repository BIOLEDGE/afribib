"""Client OAI-PMH 2.0 générique (Identify / ListRecords / GetRecord).

Utilisé par AJOL (OJS), AFRO/Global Health Library et DOAJ. Gère la pagination
par resumptionToken et le resumption gracieux (503 Retry-After).
"""
import time
import xml.etree.ElementTree as ET
from typing import Iterator

import httpx

OAI_NS = "{http://www.openarchives.org/OAI/2.0/}"


class OaiPmhError(RuntimeError):
    pass


class OaiPmhClient:
    def __init__(self, base_url: str, metadata_prefix: str = "oai_dc",
                 user_agent: str = "AfriBibBot/0.1 (+https://afribib.example/bot)",
                 request_interval: float = 1.0) -> None:
        self.base_url = base_url
        self.metadata_prefix = metadata_prefix
        self.request_interval = request_interval
        self.client = httpx.Client(timeout=120.0, follow_redirects=True,
                                   headers={"User-Agent": user_agent})
        self._last_request = 0.0

    def _throttle(self) -> None:
        delta = time.time() - self._last_request
        if delta < self.request_interval:
            time.sleep(self.request_interval - delta)
        self._last_request = time.time()

    def request(self, params: dict) -> ET.Element:
        self._throttle()
        for attempt in range(5):
            resp = self.client.get(self.base_url, params=params)
            if resp.status_code == 503:
                retry_after = int(resp.headers.get("Retry-After", "10"))
                time.sleep(retry_after)
                continue
            resp.raise_for_status()
            return ET.fromstring(resp.content)
        raise OaiPmhError(f"OAI-PMH: trop de 503 sur {self.base_url}")

    def identify(self) -> dict:
        root = self.request({"verb": "Identify"})
        el = root.find(f"{OAI_NS}Identify")
        if el is None:
            raise OaiPmhError("réponse Identify invalide")
        return {child.tag.replace(OAI_NS, ""): (child.text or "")
                for child in el}

    def list_records(self, from_: str | None = None,
                     until: str | None = None,
                     set_spec: str | None = None) -> Iterator[ET.Element]:
        """Itère sur les <record> en suivant les resumptionTokens."""
        params: dict = {"verb": "ListRecords", "metadataPrefix": self.metadata_prefix}
        if from_:
            params["from"] = from_
        if until:
            params["until"] = until
        if set_spec:
            params["set"] = set_spec

        while True:
            root = self.request(params)
            error = root.find(f"{OAI_NS}error")
            if error is not None:
                code = error.get("code", "")
                if code == "noRecordsMatch":
                    return
                raise OaiPmhError(f"OAI-PMH error {code}: {error.text}")

            records = root.findall(f".//{OAI_NS}record")
            yield from records

            token_el = root.find(f".//{OAI_NS}resumptionToken")
            if token_el is None or not (token_el.text or "").strip():
                return
            params = {"verb": "ListRecords", "resumptionToken": token_el.text.strip()}
            if token_el.get("completeListSize"):
                pass  # métrique utilisable pour la progression

    def get_record(self, identifier: str) -> ET.Element:
        root = self.request({"verb": "GetRecord", "identifier": identifier,
                             "metadataPrefix": self.metadata_prefix})
        record = root.find(f".//{OAI_NS}record")
        if record is None:
            raise OaiPmhError(f"record introuvable: {identifier}")
        return record


def oai_dc_fields(record: ET.Element) -> dict:
    """Extrait les champs DC usuels d'un <record> OAI-PMH."""
    dc = "{http://purl.org/dc/elements/1.1/}"
    header = record.find(f"{OAI_NS}header")
    metadata = record.find(f"{OAI_NS}metadata")

    def all(field: str) -> list[str]:
        return [el.text or "" for el in metadata.findall(f".//{dc}{field}")
                if el.text] if metadata is not None else []

    return {
        "identifier": (header.findtext(f"{OAI_NS}identifier") if header is not None else None),
        "datestamp": (header.findtext(f"{OAI_NS}datestamp") if header is not None else None),
        "status": (header.get("status") if header is not None else None),
        "titles": all("title"),
        "creators": all("creator"),
        "subjects": all("subject"),
        "descriptions": all("description"),
        "publishers": all("publisher"),
        "contributors": all("contributor"),
        "dates": all("date"),
        "types": all("type"),
        "formats": all("format"),
        "identifiers_raw": all("identifier"),
        "sources": all("source"),
        "languages": all("language"),
        "relations": all("relation"),
        "rights": all("rights"),
    }
