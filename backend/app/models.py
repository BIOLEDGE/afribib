"""SQLAlchemy models — miroir de backend/sql/schema.sql (tables bibliographiques clés)."""
from datetime import datetime, date

from sqlalchemy import (BigInteger, Boolean, Date, DateTime, ForeignKey, Integer,
                        JSON, String, Text, UniqueConstraint, func)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Country(Base):
    __tablename__ = "country"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    iso2: Mapped[str | None] = mapped_column(String(2), unique=True)
    iso3: Mapped[str | None] = mapped_column(String(3), unique=True)
    name_en: Mapped[str | None]
    name_fr: Mapped[str | None]
    name_pt: Mapped[str | None]
    region: Mapped[str | None] = mapped_column(String(20))


class Publisher(Base):
    __tablename__ = "publisher"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str]
    country_id: Mapped[int | None] = mapped_column(ForeignKey("country.id"))
    homepage: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Journal(Base):
    __tablename__ = "journal"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str]
    issn_print: Mapped[str | None] = mapped_column(unique=True)
    issn_electronic: Mapped[str | None] = mapped_column(unique=True)
    publisher_id: Mapped[int | None] = mapped_column(ForeignKey("publisher.id"))
    country_id: Mapped[int | None] = mapped_column(ForeignKey("country.id"))
    language: Mapped[str | None]
    open_access: Mapped[bool | None] = mapped_column(Boolean)
    license: Mapped[str | None]
    oai_endpoint: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    country: Mapped[Country | None] = relationship()


class Issue(Base):
    __tablename__ = "issue"
    __table_args__ = (UniqueConstraint("journal_id", "volume", "fascicule"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    journal_id: Mapped[int] = mapped_column(ForeignKey("journal.id"))
    volume: Mapped[str | None]
    fascicule: Mapped[str | None]
    published_on: Mapped[date | None] = mapped_column(Date)


class Source(Base):
    __tablename__ = "source"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)
    protocol: Mapped[str | None]
    base_url: Mapped[str | None]
    harvest_config: Mapped[dict | None] = mapped_column(JSONB)
    robots_txt_checked_at: Mapped[datetime | None]
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class Article(Base):
    __tablename__ = "article"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    issue_id: Mapped[int | None] = mapped_column(ForeignKey("issue.id"))
    title_original: Mapped[str]
    language: Mapped[str]
    article_type: Mapped[str | None]
    doi: Mapped[str | None] = mapped_column(unique=True)
    pmid: Mapped[str | None] = mapped_column(unique=True)
    local_ids: Mapped[dict | None] = mapped_column(JSONB)
    first_page: Mapped[str | None]
    last_page: Mapped[str | None]
    page_range: Mapped[str | None]
    pub_year: Mapped[int | None]
    pub_date: Mapped[date | None] = mapped_column(Date)
    fulltext_url: Mapped[str | None]
    license: Mapped[str | None]
    source_id: Mapped[int] = mapped_column(ForeignKey("source.id"))
    provenance: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    abstracts: Mapped[list["ArticleAbstract"]] = relationship(backref="article", cascade="all, delete")
    title_trs: Mapped[list["ArticleTitleTr"]] = relationship(backref="article", cascade="all, delete")
    authors: Mapped[list["ArticleAuthor"]] = relationship(backref="article", cascade="all, delete")
    keywords: Mapped[list["ArticleKeyword"]] = relationship(backref="article", cascade="all, delete")
    concepts: Mapped[list["ArticleConcept"]] = relationship(backref="article", cascade="all, delete")
    countries: Mapped[list["ArticleCountry"]] = relationship(backref="article", cascade="all, delete")


class ArticleTitleTr(Base):
    __tablename__ = "article_title_tr"
    article_id: Mapped[int] = mapped_column(ForeignKey("article.id"), primary_key=True)
    language: Mapped[str] = mapped_column(primary_key=True)
    title: Mapped[str]
    source: Mapped[str | None]


class ArticleAbstract(Base):
    __tablename__ = "article_abstract"
    article_id: Mapped[int] = mapped_column(ForeignKey("article.id"), primary_key=True)
    language: Mapped[str] = mapped_column(primary_key=True)
    text: Mapped[str]


class Author(Base):
    __tablename__ = "author"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    orcid: Mapped[str | None] = mapped_column(unique=True)
    full_name: Mapped[str]
    normalized_name: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Institution(Base):
    __tablename__ = "institution"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str]
    country_id: Mapped[int | None] = mapped_column(ForeignKey("country.id"))
    grid_ror_id: Mapped[str | None] = mapped_column(unique=True)


class ArticleAuthor(Base):
    __tablename__ = "article_author"
    __table_args__ = (UniqueConstraint("article_id", "author_id", "position"),)
    article_id: Mapped[int] = mapped_column(ForeignKey("article.id"), primary_key=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("author.id"), primary_key=True)
    institution_id: Mapped[int | None] = mapped_column(ForeignKey("institution.id"))
    position: Mapped[int] = mapped_column(primary_key=True)
    affiliation_raw: Mapped[str | None]
    corresponding: Mapped[bool | None] = mapped_column(Boolean, default=False)


class Concept(Base):
    __tablename__ = "concept"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ontology: Mapped[str]
    code: Mapped[str]
    label_en: Mapped[str | None]
    label_fr: Mapped[str | None]
    concept_type: Mapped[str]
    __table_args__ = (UniqueConstraint("ontology", "code"),)


class ArticleConcept(Base):
    __tablename__ = "article_concept"
    article_id: Mapped[int] = mapped_column(ForeignKey("article.id"), primary_key=True)
    concept_id: Mapped[int] = mapped_column(ForeignKey("concept.id"), primary_key=True)
    extracted_from: Mapped[str | None]
    method: Mapped[str | None]
    confidence: Mapped[float | None]


class Keyword(Base):
    __tablename__ = "keyword"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str]
    vocabulary: Mapped[str | None]
    __table_args__ = (UniqueConstraint("label", "vocabulary"),)


class ArticleKeyword(Base):
    __tablename__ = "article_keyword"
    article_id: Mapped[int] = mapped_column(ForeignKey("article.id"), primary_key=True)
    keyword_id: Mapped[int] = mapped_column(ForeignKey("keyword.id"), primary_key=True)


class ArticleCountry(Base):
    __tablename__ = "article_country"
    article_id: Mapped[int] = mapped_column(ForeignKey("article.id"), primary_key=True)
    country_id: Mapped[int] = mapped_column(ForeignKey("country.id"), primary_key=True)
    role: Mapped[str] = mapped_column(primary_key=True)


class IngestionRun(Base):
    __tablename__ = "ingestion_run"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("source.id"))
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    status: Mapped[str | None]
    stats: Mapped[dict | None] = mapped_column(JSONB)


class IngestionLog(Base):
    __tablename__ = "ingestion_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("ingestion_run.id"))
    level: Mapped[str | None]
    article_doi: Mapped[str | None]
    message: Mapped[str | None]
    payload: Mapped[dict | None] = mapped_column(JSONB)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AppUser(Base):
    __tablename__ = "app_user"
    id: Mapped[str] = mapped_column(UUID(as_uuid=True), primary_key=True,
                                    server_default=func.gen_random_uuid())
    email: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str | None]
    display_name: Mapped[str | None]
    locale: Mapped[str | None] = mapped_column(default="fr")
    role: Mapped[str | None] = mapped_column(default="visitor")
    orcid: Mapped[str | None]
    gdpr_consent_at: Mapped[datetime | None]
    gdpr_consent_version: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
