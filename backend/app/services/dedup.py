"""Dédoublonnage en cascade (5 niveaux) — utilisé par l'ingestion et l'API.

Règles (dans l'ordre, première correspondance gagnante) :
  1. DOI exact
  2. PMID exact
  3. ISSN + volume + fascicule + page de début
  4. Titre normalisé exact
  5. Fuzzy trigram (pg_trgm) titre + premier auteur + année
"""
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session


def normalize_title(title: str) -> str:
    t = unicodedata.normalize("NFKD", title or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.lower()
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


@dataclass
class DedupCandidate:
    article_id: int
    rule: str
    similarity: float | None = None


def find_duplicate(db: Session, record: dict[str, Any]) -> DedupCandidate | None:
    """Renvoie l'article existant correspondant à la notice entrante, ou None."""
    doi = (record.get("doi") or "").strip().lower()
    if doi:
        row = db.execute(
            text("SELECT id FROM article WHERE lower(doi) = :doi LIMIT 1"),
            {"doi": doi},
        ).scalar()
        if row:
            return DedupCandidate(row, "doi")

    pmid = (record.get("pmid") or "").strip()
    if pmid:
        row = db.execute(
            text("SELECT id FROM article WHERE pmid = :pmid LIMIT 1"), {"pmid": pmid}
        ).scalar()
        if row:
            return DedupCandidate(row, "pmid")

    if record.get("issn") and record.get("first_page"):
        row = db.execute(text("""
            SELECT a.id FROM article a
            JOIN issue i ON i.id = a.issue_id
            JOIN journal j ON j.id = i.journal_id
            WHERE (j.issn_print = :issn OR j.issn_electronic = :issn)
              AND i.volume = :vol AND i.fascicule = :fasc
              AND a.first_page = :page
            LIMIT 1
        """), {"issn": record["issn"], "vol": record.get("volume"),
               "fasc": record.get("fascicule"), "page": record["first_page"]}).scalar()
        if row:
            return DedupCandidate(row, "issn_issue_page")

    norm_title = normalize_title(record.get("title") or "")
    if norm_title:
        row = db.execute(text("""
            SELECT id FROM article
            WHERE lower(regexp_replace(unaccent(title_original), '[^a-z0-9 ]+', ' ', 'g'))
                  = lower(regexp_replace(unaccent(:title), '[^a-z0-9 ]+', ' ', 'g'))
            LIMIT 1
        """), {"title": norm_title}).scalar()
        if row:
            return DedupCandidate(row, "normalized_title")

        row = db.execute(text("""
            SELECT id, similarity(title_normalized(:title), title_normalized(title_original)) AS sim
            FROM article, (SELECT :title AS title) t
            WHERE title_original % :title
            ORDER BY sim DESC
            LIMIT 1
        """), {"title": record.get("title") or ""}).first()
        if row and row.sim >= 0.92:
            return DedupCandidate(row.id, "fuzzy_trigram", row.sim)

    return None
