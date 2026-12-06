"""Pipeline de traitement : notice brute -> PostgreSQL (dédoublonné) -> OpenSearch.

Étapes :
  normalize   : nettoyage, normalisation des champs, enrichissement pays
  upsert      : dédoublonnage 5 niveaux puis INSERT/UPDATE PostgreSQL
  index       : construction du document OpenSearch depuis la fiche DB
  ner         : extraction d'entités (gazetteers + spaCy) -> article_concept /
                article_country ; queue d'annotation humaine pour les cas ambigus
"""
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from connectors.base import RawRecord                      # noqa: E402
from connectors.crossref import CrossrefConnector         # noqa: E402
from app.services.dedup import normalize_title, find_duplicate  # noqa: E402

OA_LICENSES = {"CC-BY", "CC-BY-SA", "CC-BY-NC", "CC-BY-NC-SA", "CC-BY-NC-ND", "CC0"}


# ---------------------------------------------------------------- normalize

def enrich_with_crossref(record: RawRecord, connector: CrossrefConnector) -> RawRecord:
    """Complète les champs manquants via Crossref si un DOI est présent."""
    if not record.doi or (record.journal_title and record.pub_year):
        return record
    enriched = connector.fetch_by_doi(record.doi)
    if not enriched:
        return record
    for field_name in ("journal_title", "issn", "publisher", "volume", "fascicule",
                       "first_page", "last_page", "pub_year", "pub_date",
                       "license", "fulltext_url"):
        if not getattr(record, field_name) and getattr(enriched, field_name):
            setattr(record, field_name, getattr(enriched, field_name))
    if not record.authors and enriched.authors:
        record.authors = enriched.authors
    return record


# ---------------------------------------------------------------- upsert

def get_or_create_journal(db: Session, rec: RawRecord) -> int | None:
    if not rec.journal_title:
        return None
    row = db.execute(text("""
        INSERT INTO journal (title, issn_print, publisher_id, license, open_access)
        VALUES (:title, :issn, (SELECT id FROM publisher WHERE name = :pub),
                :license, :oa)
        ON CONFLICT (title, publisher_id) DO UPDATE SET title = EXCLUDED.title
        RETURNING id
    """), {"title": rec.journal_title, "issn": rec.issn, "pub": rec.publisher,
           "license": rec.license, "oa": (rec.license or "") in OA_LICENSES})
    return row.scalar()


def get_or_create_issue(db: Session, journal_id: int | None,
                        rec: RawRecord) -> int | None:
    if journal_id is None:
        return None
    return db.execute(text("""
        INSERT INTO issue (journal_id, volume, fascicule)
        VALUES (:jid, :vol, :fasc)
        ON CONFLICT (journal_id, volume, fascicule) DO UPDATE SET fascicule = EXCLUDED.fascicule
        RETURNING id
    """), {"jid": journal_id, "vol": rec.volume, "fasc": rec.fascicule}).scalar()


def get_or_create_author(db: Session, full_name: str) -> int:
    return db.execute(text("""
        INSERT INTO author (full_name, normalized_name)
        VALUES (:name, :norm)
        ON CONFLICT (normalized_name) DO UPDATE SET normalized_name = EXCLUDED.normalized_name
        RETURNING id
    """), {"name": full_name,
           "norm": normalize_title(full_name)}).scalar()


def upsert_article(db: Session, rec: RawRecord, run_id: int) -> dict[str, Any]:
    """Insère ou met à jour l'article après dédoublonnage. Renvoie l'action effectuée."""
    rec_dict = {
        "doi": rec.doi, "pmid": rec.pmid, "issn": rec.issn,
        "volume": rec.volume, "fascicule": rec.fascicule,
        "first_page": rec.first_page, "title": rec.title,
    }
    duplicate = find_duplicate(db, rec_dict)

    journal_id = get_or_create_journal(db, rec)
    issue_id = get_or_create_issue(db, journal_id, rec)
    source_id = db.execute(text("SELECT id FROM source WHERE name = :s"),
                           {"s": rec.source}).scalar()
    if source_id is None:
        source_id = db.execute(
            text("INSERT INTO source (name) VALUES (:s) RETURNING id"),
            {"s": rec.source}).scalar()

    if duplicate:
        article_id = duplicate.article_id
        db.execute(text("""
            UPDATE article SET
              title_original = COALESCE(:title, title_original),
              doi = COALESCE(:doi, doi), pmid = COALESCE(:pmid, pmid),
              fulltext_url = COALESCE(:url, fulltext_url),
              license = COALESCE(:license, license),
              updated_at = now()
            WHERE id = :id
        """), {"title": rec.title, "doi": rec.doi, "pmid": rec.pmid,
               "url": rec.fulltext_url, "license": rec.license, "id": article_id})
        action = "updated"
    else:
        article_id = db.execute(text("""
            INSERT INTO article (issue_id, title_original, language, article_type,
                                 doi, pmid, local_ids, first_page, last_page, page_range,
                                 pub_year, pub_date, fulltext_url, license, source_id,
                                 provenance)
            VALUES (:issue_id, :title, :lang, :atype, :doi, :pmid, :local_ids::jsonb,
                    :fp, :lp, :pr, :year, :pub_date, :url, :license, :source_id,
                    :provenance::jsonb)
            RETURNING id
        """), {"issue_id": issue_id, "title": rec.title, "lang": rec.language,
               "atype": rec.article_type, "doi": rec.doi, "pmid": rec.pmid,
               "local_ids": json_safe(rec.local_ids), "fp": rec.first_page,
               "lp": rec.last_page,
               "pr": f"{rec.first_page}-{rec.last_page}" if rec.first_page else None,
               "year": rec.pub_year, "pub_date": rec.pub_date,
               "url": rec.fulltext_url, "license": rec.license,
               "source_id": source_id, "provenance": json_safe(rec.provenance)}).scalar()
        action = "created"
        if rec.abstract:
            db.execute(text("""
                INSERT INTO article_abstract (article_id, language, text)
                VALUES (:aid, :lang, :txt) ON CONFLICT DO NOTHING
            """), {"aid": article_id, "lang": rec.abstract_language or rec.language,
                   "txt": rec.abstract})
        for pos, au in enumerate(rec.authors, start=1):
            author_id = get_or_create_author(db, au["full_name"])
            db.execute(text("""
                INSERT INTO article_author (article_id, author_id, position, affiliation_raw)
                VALUES (:aid, :auid, :pos, :aff) ON CONFLICT DO NOTHING
            """), {"aid": article_id, "auid": author_id, "pos": pos,
                   "aff": au.get("affiliation")})
        for kw in rec.keywords:
            kw_id = db.execute(text("""
                INSERT INTO keyword (label, vocabulary)
                VALUES (:label, 'author')
                ON CONFLICT (label, vocabulary) DO UPDATE SET label = EXCLUDED.label
                RETURNING id
            """), {"label": kw.strip()}).scalar()
            db.execute(text("""
                INSERT INTO article_keyword (article_id, keyword_id)
                VALUES (:aid, :kid) ON CONFLICT DO NOTHING
            """), {"aid": article_id, "kid": kw_id})

    for iso2 in rec.countries_iso2:
        db.execute(text("""
            INSERT INTO article_country (article_id, country_id, role)
            SELECT :aid, c.id, 'study' FROM country c WHERE c.iso2 = :iso
            ON CONFLICT DO NOTHING
        """), {"aid": article_id, "iso": iso2})

    db.execute(text("""
        INSERT INTO ingestion_log (run_id, level, article_doi, message)
        VALUES (:run_id, 'info', :doi, :msg)
    """), {"run_id": run_id, "doi": rec.doi, "msg": f"{action}: {rec.title[:120]}"})
    return {"action": action, "article_id": article_id}


def json_safe(obj: Any) -> str:
    import json
    return json.dumps(obj, ensure_ascii=False, default=str)


# ---------------------------------------------------------------- indexation

def build_index_document(db: Session, article_id: int) -> dict:
    row = db.execute(text("""
        SELECT a.id, a.title_original, a.language, a.article_type, a.doi, a.pmid,
               a.first_page, a.pub_year, a.pub_date, a.fulltext_url, a.license,
               j.title AS journal_title, j.issn_print, j.open_access,
               i.volume, i.fascicule, s.name AS source_name
        FROM article a
        LEFT JOIN issue i ON i.id = a.issue_id
        LEFT JOIN journal j ON j.id = i.journal_id
        LEFT JOIN source s ON s.id = a.source_id
        WHERE a.id = :id
    """), {"id": article_id}).mappings().first()
    if row is None:
        raise ValueError(f"article {article_id} introuvable")

    abstracts = dict(db.execute(
        text("SELECT language, text FROM article_abstract WHERE article_id = :id"),
        {"id": article_id}).all())
    authors = [dict(m) for m in db.execute(text("""
        SELECT au.full_name AS name, COALESCE(inst.name, aa.affiliation_raw) AS affiliation
        FROM article_author aa JOIN author au ON au.id = aa.author_id
        LEFT JOIN institution inst ON inst.id = aa.institution_id
        WHERE aa.article_id = :id ORDER BY aa.position
    """), {"id": article_id}).mappings().all()]
    keywords = [r[0] for r in db.execute(text("""
        SELECT k.label FROM article_keyword ak JOIN keyword k ON k.id = ak.keyword_id
        WHERE ak.article_id = :id"""), {"id": article_id}).all()]
    concepts: dict[str, list[str]] = {}
    for m in db.execute(text("""
        SELECT c.concept_type, COALESCE(c.label_en, c.code) AS label
        FROM article_concept ac JOIN concept c ON c.id = ac.concept_id
        WHERE ac.article_id = :id
    """), {"id": article_id}).mappings():
        concepts.setdefault(m["concept_type"], []).append(m["label"])
    countries_iso3, regions = [], []
    for m in db.execute(text("""
        SELECT c.iso3, c.region FROM article_country ac
        JOIN country c ON c.id = ac.country_id
        WHERE ac.article_id = :id AND ac.role = 'study'
    """), {"id": article_id}).mappings():
        if m["iso3"] and m["iso3"] not in countries_iso3:
            countries_iso3.append(m["iso3"])
        if m["region"] and m["region"] not in regions:
            regions.append(m["region"])

    title = row["title_original"]
    return {
        "id": row["id"],
        "title": title,
        "abstract": " ".join(abstracts.values()),
        "authors": authors,
        "institutions": sorted({a["affiliation"] for a in authors if a.get("affiliation")}),
        "keywords": keywords,
        "concepts": concepts,
        "countries": countries_iso3,
        "regions": regions,
        "journal": row["journal_title"],
        "issn": row["issn_print"],
        "volume": row["volume"],
        "issue": row["fascicule"],
        "doi": row["doi"],
        "pmid": row["pmid"],
        "year": row["pub_year"],
        "pub_date": row["pub_date"].isoformat() if row["pub_date"] else None,
        "language": row["language"],
        "article_type": row["article_type"],
        "license": row["license"],
        "is_open_access": bool(row["open_access"]),
        "has_fulltext": bool(row["fulltext_url"]),
        "fulltext_url": row["fulltext_url"],
        "source": row["source_name"],
        "sourced_at": None,
    }
