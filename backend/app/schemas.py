"""Schémas Pydantic (API v1)."""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

class AuthorOut(BaseModel):
    full_name: str
    orcid: str | None = None
    institution: str | None = None
    affiliation_raw: str | None = None
    corresponding: bool = False


class ConceptOut(BaseModel):
    ontology: str
    code: str
    label_en: str | None = None
    label_fr: str | None = None
    concept_type: str
    confidence: float | None = None
    method: str | None = None


class ArticleOut(BaseModel):
    id: int
    title_original: str
    title_en: str | None = None
    title_fr: str | None = None
    abstracts: dict[str, str] = {}
    authors: list[AuthorOut] = []
    keywords: list[str] = []
    concepts: list[ConceptOut] = []
    countries: list[str] = []
    journal_title: str | None = None
    issn: str | None = None
    volume: str | None = None
    fascicule: str | None = None
    pages: str | None = None
    doi: str | None = None
    pmid: str | None = None
    pub_year: int | None = None
    pub_date: date | None = None
    language: str
    article_type: str | None = None
    license: str | None = None
    is_open_access: bool = False
    fulltext_url: str | None = None
    source: str | None = None
    cited_by_count: int | None = None
    created_at: datetime | None = None


class SearchFilters(BaseModel):
    year_from: int | None = None
    year_to: int | None = None
    countries: list[str] = []
    regions: list[str] = []
    journals: list[str] = []
    languages: list[str] = []
    article_types: list[str] = []
    diseases: list[str] = []
    pathogens: list[str] = []
    drugs: list[str] = []
    interventions: list[str] = []
    populations: list[str] = []
    is_open_access: bool | None = None
    has_fulltext: bool | None = None


class SearchRequest(BaseModel):
    query: str = ""
    advanced_query: str | None = Field(
        default=None,
        description="Requête par champs ex. title:(palu* AND resistance) AND country:SN AND year:[2015 TO *]",
    )
    natural_query: str | None = Field(
        default=None,
        description="Requête en langage naturel, traduite en requête structurée côté serveur.",
    )
    filters: SearchFilters = SearchFilters()
    sort: Literal["relevance", "date_desc", "date_asc", "citations"] = "relevance"
    page_size: int = Field(default=20, ge=1, le=100)
    page_token: str | None = None


class FacetBucket(BaseModel):
    value: str
    count: int


class Facets(BaseModel):
    year: list[FacetBucket] = []
    journal: list[FacetBucket] = []
    country: list[FacetBucket] = []
    region: list[FacetBucket] = []
    language: list[FacetBucket] = []
    disease: list[FacetBucket] = []
    pathogen: list[FacetBucket] = []
    article_type: list[FacetBucket] = []
    author: list[FacetBucket] = []
    institution: list[FacetBucket] = []
    intervention: list[FacetBucket] = []
    species: list[FacetBucket] = []


class SearchResult(BaseModel):
    total: int
    next_page_token: str | None = None
    results: list[ArticleOut]
    facets: Facets
    translated_query: dict | None = None
