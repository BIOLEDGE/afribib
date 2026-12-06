"""Routes bibliographiques : fiche article, recherche, facettes, exports, citations."""
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas import SearchRequest, SearchResult, Facets, FacetBucket
from app.services import exporter, opensearch as os_service

router = APIRouter(prefix="/v1/articles", tags=["articles"])


def _article_from_db(db: Session, article_id: int) -> dict:
    row = db.execute(text("""
        SELECT a.id, a.title_original, a.language, a.article_type, a.doi, a.pmid,
               a.first_page, a.last_page, a.page_range, a.pub_year, a.pub_date,
               a.fulltext_url, a.license, a.local_ids, a.provenance,
               j.title AS journal_title, j.issn_print, j.issn_electronic,
               j.open_access, i.volume, i.fascicule, s.name AS source_name
        FROM article a
        LEFT JOIN issue i ON i.id = a.issue_id
        LEFT JOIN journal j ON j.id = i.journal_id
        LEFT JOIN source s ON s.id = a.source_id
        WHERE a.id = :id
    """), {"id": article_id}).mappings().first()
    if row is None:
        raise HTTPException(404, "article introuvable")

    abstracts = dict(db.execute(
        text("SELECT language, text FROM article_abstract WHERE article_id = :id"),
        {"id": article_id}).all())
    title_trs = dict(db.execute(
        text("SELECT language, title FROM article_title_tr WHERE article_id = :id"),
        {"id": article_id}).all())
    authors = [dict(m) for m in db.execute(text("""
        SELECT au.full_name, au.orcid, aa.corresponding,
               COALESCE(inst.name, aa.affiliation_raw) AS institution,
               aa.affiliation_raw
        FROM article_author aa
        JOIN author au ON au.id = aa.author_id
        LEFT JOIN institution inst ON inst.id = aa.institution_id
        WHERE aa.article_id = :id ORDER BY aa.position
    """), {"id": article_id}).mappings().all()]
    keywords = [r[0] for r in db.execute(text("""
        SELECT k.label FROM article_keyword ak JOIN keyword k ON k.id = ak.keyword_id
        WHERE ak.article_id = :id
    """), {"id": article_id}).all()]
    concepts = [dict(m) for m in db.execute(text("""
        SELECT c.ontology, c.code, c.label_en, c.label_fr, c.concept_type,
               ac.confidence, ac.method
        FROM article_concept ac JOIN concept c ON c.id = ac.concept_id
        WHERE ac.article_id = :id
    """), {"id": article_id}).mappings().all()]
    countries = [r[0] for r in db.execute(text("""
        SELECT c.iso3 FROM article_country ac JOIN country c ON c.id = ac.country_id
        WHERE ac.article_id = :id AND ac.role = 'study'
    """), {"id": article_id}).all()]
    cited_by = db.execute(
        text("SELECT count(*) FROM article_citation WHERE cited_id = :id"),
        {"id": article_id}).scalar()

    return {
        "id": row["id"],
        "title_original": row["title_original"],
        "title_fr": title_trs.get("fr"),
        "title_en": title_trs.get("en"),
        "abstracts": abstracts,
        "authors": authors,
        "keywords": keywords,
        "concepts": concepts,
        "countries": countries,
        "journal_title": row["journal_title"],
        "issn": row["issn_print"] or row["issn_electronic"],
        "volume": row["volume"],
        "fascicule": row["fascicule"],
        "pages": row["page_range"],
        "doi": row["doi"],
        "pmid": row["pmid"],
        "pub_year": row["pub_year"],
        "pub_date": row["pub_date"],
        "language": row["language"],
        "article_type": row["article_type"],
        "license": row["license"],
        "is_open_access": bool(row["open_access"]),
        "fulltext_url": row["fulltext_url"],
        "source": row["source_name"],
        "cited_by_count": cited_by,
    }


@router.get("/{article_id}", response_model=dict)
def get_article(article_id: int, db: Session = Depends(get_db)):
    return _article_from_db(db, article_id)


@router.get("/{article_id}/export")
def export_article(article_id: int,
                   fmt: Literal["ris", "bibtex", "csv", "jsonld", "jats"] = "ris",
                   db: Session = Depends(get_db)):
    return _export_response([_article_from_db(db, article_id)], fmt)


@router.get("/{article_id}/cite")
def cite_article(article_id: int,
                 style: Literal["apa", "vancouver", "chicago"] = "apa",
                 db: Session = Depends(get_db)):
    return {"citation": exporter.to_citation(_article_from_db(db, article_id), style)}


@router.get("/{article_id}/similar")
def similar_articles(article_id: int, k: int = Query(5, ge=1, le=20),
                     client=Depends(os_service.get_client)):
    """Articles similaires : kNN sur l'embedding de l'article."""
    doc = client.get(index=os_service.settings.opensearch_index, id=str(article_id))
    emb = doc["_source"].get("embedding")
    if not emb:
        return {"results": []}
    body = {
        "size": k,
        "query": {"knn": {"embedding": {"vector": emb, "k": k}}},
        "_source": ["title", "authors.name", "journal", "year", "doi"],
        "query_filter": {"bool": {"must_not": [{"ids": {"values": [str(article_id)]}}]}},
    }
    res = client.search(index=os_service.settings.opensearch_index, body=body)
    return {"results": [{"id": h["_id"], **h["_source"]} for h in res["hits"]["hits"]]}


# ---------------------------------------------------------------- recherche

search_router = APIRouter(prefix="/v1/search", tags=["search"])


@search_router.post("", response_model=SearchResult)
def search(req: SearchRequest, client=Depends(os_service.get_client)):
    os_service.ensure_index(client)
    body, translated = os_service.build_query(req.model_dump())
    res = os_service.search(client, body)

    hits = res["hits"]["hits"]
    results = [_source_to_article(h["_source"]) for h in hits]
    facets = Facets()
    for name, buckets in (res.get("aggregations") or {}).items():
        fb = [FacetBucket(value=b["key"], count=b["doc_count"]) for b in buckets.get("buckets", [])]
        if hasattr(facets, name):
            setattr(facets, name, fb)

    sort_values = hits[-1].get("sort") if len(hits) == req.page_size else None
    return SearchResult(
        total=res["hits"]["total"]["value"],
        next_page_token=json.dumps(sort_values) if sort_values else None,
        results=results,
        facets=facets,
        translated_query=translated,
    )


def _source_to_article(src: dict) -> dict:
    return {
        "id": src.get("id"),
        "title_original": src.get("title", ""),
        "abstracts": {"raw": src.get("abstract", "")},
        "authors": [{"full_name": au.get("name", "")} for au in src.get("authors") or []],
        "keywords": src.get("keywords") or [],
        "countries": src.get("countries") or [],
        "journal_title": src.get("journal"),
        "issn": src.get("issn"),
        "volume": src.get("volume"),
        "fascicule": src.get("issue"),
        "pages": src.get("pages"),
        "doi": src.get("doi"),
        "pmid": src.get("pmid"),
        "pub_year": src.get("year"),
        "pub_date": src.get("pub_date"),
        "language": src.get("language"),
        "article_type": src.get("article_type"),
        "license": src.get("license"),
        "is_open_access": src.get("is_open_access", False),
        "fulltext_url": src.get("fulltext_url"),
        "source": src.get("source"),
    }


# ---------------------------------------------------------------- export en masse

def _export_response(articles: list[dict], fmt: str) -> Response:
    if fmt == "ris":
        return PlainTextResponse(exporter.to_ris(articles),
                                 media_type="application/x-research-info-systems")
    if fmt == "bibtex":
        return PlainTextResponse(exporter.to_bibtex(articles),
                                 media_type="application/x-bibtex")
    if fmt == "csv":
        return PlainTextResponse(exporter.to_csv(articles), media_type="text/csv")
    if fmt == "jsonld":
        return Response(content=json.dumps(exporter.to_jsonld(articles), ensure_ascii=False),
                        media_type="application/ld+json")
    if fmt == "jats":
        return PlainTextResponse(exporter.to_jats(articles), media_type="application/xml")
    raise HTTPException(400, f"format inconnu: {fmt}")


@search_router.post("/export")
def export_search(payload: SearchRequest,
                  fmt: Literal["ris", "bibtex", "csv", "jsonld", "jats"] = "ris",
                  client=Depends(os_service.get_client)):
    """Export en masse des résultats courants (limite 10 000 notices)."""
    req = payload.model_dump()
    req["page_size"] = 10000
    body, _ = os_service.build_query(req)
    body.pop("aggregations", None)
    res = os_service.search(client, body)
    articles = [_source_to_article(h["_source"]) for h in res["hits"]["hits"]]
    return _export_response(articles, fmt)
