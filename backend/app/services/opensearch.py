"""Client OpenSearch : création d'index, indexation d'articles, recherche avec facettes."""
import json
from typing import Any

from opensearchpy import OpenSearch

from app.config import get_settings

settings = get_settings()


def get_client() -> OpenSearch:
    return OpenSearch(
        hosts=[settings.opensearch_url],
        http_auth=(settings.opensearch_user, settings.opensearch_password),
        use_ssl=settings.opensearch_url.startswith("https"),
        verify_certs=False,
        ssl_show_warn=False,
    )


INDEX_MAPPING = {
    "settings": {
        "index": {"knn": True},
        "analysis": {
            "analyzer": {
                "default_analyzer": {"type": "standard"},
                "french_analyzer": {"type": "french"},
                "english_analyzer": {"type": "english"},
            }
        },
    },
    "mappings": {
        "properties": {
            "title": {"type": "text", "analyzer": "standard", "fields": {
                "fr": {"type": "text", "analyzer": "french"},
                "en": {"type": "text", "analyzer": "english"},
                "keyword": {"type": "keyword", "normalizer": "lowercase"},
            }},
            "abstract": {"type": "text", "fields": {
                "fr": {"type": "text", "analyzer": "french"},
                "en": {"type": "text", "analyzer": "english"},
            }},
            "authors": {"type": "nested", "properties": {
                "name": {"type": "text", "fields": {"raw": {"type": "keyword"}}},
            }},
            "institutions": {"type": "keyword"},
            "keywords": {"type": "keyword"},
            "concepts": {
                "properties": {
                    "disease": {"type": "keyword"},
                    "symptom": {"type": "keyword"},
                    "drug": {"type": "keyword"},
                    "intervention": {"type": "keyword"},
                    "pathogen": {"type": "keyword"},
                    "species": {"type": "keyword"},
                    "population": {"type": "keyword"},
                }
            },
            "countries": {"type": "keyword"},
            "regions": {"type": "keyword"},
            "journal": {"type": "keyword"},
            "issn": {"type": "keyword"},
            "volume": {"type": "keyword"},
            "issue": {"type": "keyword"},
            "doi": {"type": "keyword"},
            "pmid": {"type": "keyword"},
            "year": {"type": "integer"},
            "pub_date": {"type": "date"},
            "language": {"type": "keyword"},
            "article_type": {"type": "keyword"},
            "license": {"type": "keyword"},
            "is_open_access": {"type": "boolean"},
            "has_fulltext": {"type": "boolean"},
            "fulltext_url": {"type": "keyword"},
            "source": {"type": "keyword"},
            "cited_by_count": {"type": "integer"},
            "embedding": {
                "type": "knn_vector",
                "dimension": 768,
                "method": {"name": "hnsw", "space_type": "cosinesimil", "engine": "nmslib"},
            },
            "sourced_at": {"type": "date"},
        }
    },
}

FACET_FIELDS = {
    "year": "year",
    "journal": "journal",
    "country": "countries",
    "region": "regions",
    "language": "language",
    "disease": "concepts.disease",
    "pathogen": "concepts.pathogen",
    "drug": "concepts.drug",
    "intervention": "concepts.intervention",
    "species": "concepts.species",
    "population": "concepts.population",
    "article_type": "article_type",
    "author": "authors.name.raw",
    "institution": "institutions",
}

SORTS = {
    "relevance": ["_score", {"pub_date": "desc"}],
    "date_desc": [{"pub_date": "desc"}, "_score"],
    "date_asc": [{"pub_date": "asc"}, "_score"],
    "citations": [{"cited_by_count": "desc"}, "_score"],
}

FIELD_PREFIXES = {
    "title": "title",
    "ti": "title",
    "abstract": "abstract",
    "ab": "abstract",
    "author": "authors.name",
    "au": "authors.name",
    "keyword": "keywords",
    "kw": "keywords",
    "disease": "concepts.disease",
    "maladie": "concepts.disease",
    "drug": "concepts.drug",
    "medicament": "concepts.drug",
    "pathogen": "concepts.pathogen",
    "species": "concepts.species",
    "population": "concepts.population",
    "country": "countries",
    "pays": "countries",
    "region": "regions",
    "journal": "journal",
    "year": "year",
    "annee": "year",
    "type": "article_type",
    "language": "language",
    "langue": "language",
}


def ensure_index(client: OpenSearch) -> None:
    if not client.indices.exists(settings.opensearch_index):
        client.indices.create(settings.opensearch_index, body=INDEX_MAPPING)


def index_article(client: OpenSearch, doc: dict[str, Any]) -> None:
    client.index(index=settings.opensearch_index, id=str(doc["id"]), body=doc,
                 refresh="wait_for")


def build_query(req_dict: dict) -> tuple[dict, dict | None]:
    """Traduit la requête utilisateur (simple, avancée, NL) en DSL OpenSearch."""
    filters: list[dict] = []
    f = req_dict.get("filters") or {}

    def terms(field: str, values: list, kind: str = "terms") -> dict:
        return {kind: {field: values}} if kind == "terms" else {kind: {field: values}}

    if f.get("countries"):
        filters.append(terms("countries", f["countries"]))
    if f.get("regions"):
        filters.append(terms("regions", f["regions"]))
    if f.get("journals"):
        filters.append(terms("journal", f["journals"]))
    if f.get("languages"):
        filters.append(terms("language", f["languages"]))
    if f.get("article_types"):
        filters.append(terms("article_type", f["article_types"]))
    for key, field in (("diseases", "concepts.disease"), ("pathogens", "concepts.pathogen"),
                       ("drugs", "concepts.drug"), ("interventions", "concepts.intervention"),
                       ("populations", "concepts.population")):
        if f.get(key):
            filters.append(terms(field, f[key]))
    year_range: dict = {}
    if f.get("year_from"):
        year_range["gte"] = f["year_from"]
    if f.get("year_to"):
        year_range["lte"] = f["year_to"]
    if year_range:
        filters.append({"range": {"year": year_range}})
    if f.get("is_open_access") is not None:
        filters.append({"term": {"is_open_access": f["is_open_access"]}})
    if f.get("has_fulltext") is not None:
        filters.append({"term": {"has_fulltext": f["has_fulltext"]}})

    must: list[dict] = []
    natural_translation = None

    if req_dict.get("natural_query"):
        translated = translate_natural_query(req_dict["natural_query"])
        natural_translation = translated
        eq = translated_to_es(translated)
        if eq:
            must.extend(eq)

    if req_dict.get("advanced_query"):
        must.append({"query_string": {
            "query": advanced_to_es(req_dict["advanced_query"]),
            "default_operator": "AND",
            "fields": ["title^3", "abstract^2", "keywords^2", "authors.name^2", "journal^2"],
            "fuzziness": "AUTO",
        }})

    simple_q = (req_dict.get("query") or "").strip()
    if simple_q and not must:
        must.append({
            "multi_match": {
                "query": simple_q,
                "fields": ["title^3", "abstract^2", "keywords^2", "authors.name^2",
                           "journal^2", "concepts.*"],
                "type": "best_fields",
                "fuzziness": "AUTO",
            }
        })

    body: dict = {
        "query": {
            "bool": {
                "must": must or [{"match_all": {}}],
                "filter": filters,
            }
        },
        "sort": SORTS.get(req_dict.get("sort", "relevance")),
        "aggs": {name: {"terms": {"field": field, "size": 30}}
                 for name, field in FACET_FIELDS.items()},
        "size": req_dict.get("page_size", 20),
    }
    if req_dict.get("page_token"):
        body["search_after"] = json.loads(req_dict["page_token"])
    return body, natural_translation

def translate_natural_query(nl: str) -> dict:
    """Placeholder déterministe NL → structuré. Brancher ici un LLM ou un modèle seq2seq.

    Ex. « études sur le paludisme résistant chez l'enfant au Sénégal depuis 2015 »
    -> {"diseases": ["paludisme"], "keywords_free": ["résistance"], "population": "enfant",
        "countries": ["Sénégal"], "year_from": 2015}
    """
    raise NotImplementedError("brancher le moteur NL->structuré (LLM / seq2seq) ici")


def translated_to_es(translated: dict) -> list[dict]:
    clauses = []
    if translated.get("diseases"):
        clauses.append({"terms": {"concepts.disease": translated["diseases"]}})
    if translated.get("countries"):
        clauses.append({"terms": {"countries": translated["countries"]}})
    if translated.get("year_from"):
        clauses.append({"range": {"year": {"gte": translated["year_from"]}}})
    free = translated.get("keywords_free")
    if free:
        clauses.append({"multi_match": {"query": " ".join(free),
                                        "fields": ["title^3", "abstract^2"]}})
    return clauses


def advanced_to_es(q: str) -> str:
    """Convertit les préfixes FR/EN en noms de champs OpenSearch."""
    out = q
    for prefix, field in FIELD_PREFIXES.items():
        out = out.replace(f"{prefix}:", f"{field}:")
    return out


def search(client: OpenSearch, body: dict) -> dict:
    return client.search(index=settings.opensearch_index, body=body)
