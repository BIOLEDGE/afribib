"""Connecteur AJOL (African Journals Online).

AJOL est propulsé par OJS : chaque revue expose un endpoint OAI-PMH à
https://www.ajol.info/index.php/{journal_code}/oai et le catalogue de revues
est accessible via https://www.ajol.info/index.php/ajol/journals/search (HTML).

Stratégie conforme :
  - protocole privilégié = OAI-PMH (métadonnées oai_dc ; certaines revues
    exposent 'ojs' ou 'marc21') ;
  - le listing HTML des revues actives est aspiré avec robots.txt vérifié,
    User-Agent identifié, 1 req/s ;
  - pas de téléchargement de PDF sans licence CC/permission : on enregistre
    le lien plein texte et la licence déclarée ;
  - respect des CGU AJOL : usage non commercial, attribution de la source,
    pas de ré-hébergement du contenu.

À faire avant la production : signer l'accord de moissonnage AJOL (l'API
officielle partenaire, si accordée, remplace le listing HTML).
"""
import json
import re
from datetime import datetime
from typing import Iterator

from connectors.base import Connector, HttpMixin, RawRecord
from connectors.oai_pmh import OaiPmhClient, oai_dc_fields

AJOL_BASE = "https://www.ajol.info"
OAI_TEMPLATE = AJOL_BASE + "/index.php/{code}/oai"
JOURNALS_API = AJOL_BASE + "/api/journals"          # si l'API est disponible
JOURNALS_LIST_URL = AJOL_BASE + "/index.php/ajol/journals/search?query=health"

TYPE_MAP = {
    "article": "original",
    "review article": "review",
    "case report": "case_report",
    "case report/review": "case_report",
    "meta-analysis": "meta_analysis",
    "systematic review": "meta_analysis",
    "letter": "letter",
    "editorial": "letter",
    "short communication": "original",
}


def guess_article_type(types: list[str]) -> str:
    for t in types:
        t_norm = (t or "").strip().lower()
        if t_norm in TYPE_MAP:
            return TYPE_MAP[t_norm]
        for key, val in TYPE_MAP.items():
            if key in t_norm:
                return val
    return "original"


class AjolConnector(HttpMixin, Connector):
    name = "ajol"
    protocol = "oai_pmh"

    def __init__(self, journal_codes: list[str] | None = None) -> None:
        super().__init__(AJOL_BASE)
        self.journal_codes = journal_codes or []

    # -------------------------------------------------- découverte des revues

    def discover_journal_codes(self) -> list[str]:
        """Codes de revues actives. Essaie l'API officielle puis le listing HTML."""
        try:
            resp = self.get(JOURNALS_API)
            data = resp.json()
            codes = [j["code"] for j in data.get("data", data.get("journals", []))
                     if j.get("code")]
            if codes:
                return codes
        except Exception:
            pass

        html = self.get(JOURNALS_LIST_URL).text
        # Les liens OJS ressemblent à /index.php/<code>/about — on filtre les codes santé
        codes = sorted(set(re.findall(r"/index\.php/([a-z0-9_-]+)/about", html)))
        return codes

    # -------------------------------------------------- harvest

    def fetch(self, since: datetime | None = None) -> Iterator[RawRecord]:
        codes = self.journal_codes or self.discover_journal_codes()
        for code in codes:
            endpoint = OAI_TEMPLATE.format(code=code)
            client = OaiPmhClient(endpoint, metadata_prefix="oai_dc",
                                  user_agent=self.USER_AGENT,
                                  request_interval=self.REQUEST_INTERVAL)
            try:
                client.identify()
            except Exception:
                continue  # revue sans OAI-PMH actif
            from_ = since.strftime("%Y-%m-%d") if since else None
            for record in client.list_records(from_=from_):
                raw = oai_dc_fields(record)
                if raw.get("status") == "deleted":
                    continue
                rec = self._to_record(code, raw)
                if rec is not None:
                    yield rec

    def _to_record(self, code: str, raw: dict) -> RawRecord | None:
        titles = raw.get("titles") or []
        if not titles:
            return None

        doi = None
        fulltext_url = None
        for ident in raw.get("identifiers_raw") or []:
            if "doi.org/" in ident:
                doi = ident.split("doi.org/", 1)[1]
            elif ident.startswith("http"):
                fulltext_url = ident
        if not fulltext_url:
            for rel in raw.get("relations") or []:
                if rel.startswith("http"):
                    fulltext_url = rel

        pub_date = (raw.get("dates") or [None])[0]
        pub_year = None
        if pub_date:
            m = re.match(r"(\d{4})", pub_date)
            if m:
                pub_year = int(m.group(1))

        license_text = (raw.get("rights") or [None])[0]
        license_code = None
        if license_text:
            m = re.search(r"CC[- ](BY[^,\s]*)", license_text, re.IGNORECASE)
            license_code = f"CC-{m.group(1).upper()}" if m else "custom"

        language = (raw.get("languages") or ["en"])[0][:2].lower()
        abstract = (raw.get("descriptions") or [""])[0] or None

        return RawRecord(
            source=self.name,
            title=titles[0].strip(),
            language=language,
            doi=doi,
            local_ids={"ajol_code": code,
                       "oai_identifier": raw.get("identifier")},
            abstract=abstract,
            abstract_language=language,
            authors=[{"full_name": c.strip()} for c in raw.get("creators") or []],
            keywords=list(raw.get("subjects") or []),
            journal_title=(raw.get("sources") or [None])[0],
            publisher=(raw.get("publishers") or [None])[0],
            pub_year=pub_year,
            pub_date=pub_date,
            article_type=guess_article_type(raw.get("types") or []),
            license=license_code,
            fulltext_url=fulltext_url,
            provenance={
                "source": self.name,
                "url": fulltext_url,
                "oai_identifier": raw.get("identifier"),
                "harvested_at": self.now_iso(),
                "content_hash": self._hash(raw),
            },
        )

    @staticmethod
    def _hash(raw: dict) -> str:
        import hashlib
        payload = json.dumps(raw, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(payload.encode()).hexdigest()
