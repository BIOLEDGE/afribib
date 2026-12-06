-- =====================================================================
-- AfriBib — Schéma relationnel bibliographique (PostgreSQL 16, 3NF)
-- =====================================================================
BEGIN;

CREATE TABLE IF NOT EXISTS country (
    id       SERIAL PRIMARY KEY,
    iso2     TEXT UNIQUE,
    iso3     TEXT UNIQUE,
    name_en  TEXT,
    name_fr  TEXT,
    name_pt  TEXT,
    region   TEXT CHECK (region IN ('north','west','central','east','southern') OR region IS NULL)
);

CREATE TABLE IF NOT EXISTS publisher (
    id         SERIAL PRIMARY KEY,
    name       TEXT NOT NULL,
    country_id INT REFERENCES country(id),
    homepage   TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS journal (
    id              SERIAL PRIMARY KEY,
    title           TEXT NOT NULL,
    issn_print      TEXT UNIQUE,
    issn_electronic TEXT UNIQUE,
    publisher_id    INT REFERENCES publisher(id),
    country_id      INT REFERENCES country(id),
    language        TEXT,
    open_access     BOOLEAN,
    license         TEXT,
    oai_endpoint    TEXT,
    created_at      TIMESTAMPTZ DEFAULT now(),
    UNIQUE (title, publisher_id)
);

CREATE TABLE IF NOT EXISTS issue (
    id           SERIAL PRIMARY KEY,
    journal_id   INT NOT NULL REFERENCES journal(id),
    volume       TEXT,
    fascicule    TEXT,
    published_on DATE,
    UNIQUE (journal_id, volume, fascicule)
);

CREATE TABLE IF NOT EXISTS source (
    id          SERIAL PRIMARY KEY,
    name        TEXT UNIQUE NOT NULL,
    protocol    TEXT CHECK (protocol IN ('oai_pmh','api','crawler') OR protocol IS NULL),
    base_url    TEXT,
    harvest_config JSONB,
    robots_txt_checked_at TIMESTAMPTZ,
    enabled     BOOLEAN DEFAULT true
);

CREATE TABLE IF NOT EXISTS article (
    id             BIGSERIAL PRIMARY KEY,
    issue_id       INT REFERENCES issue(id),
    title_original TEXT NOT NULL,
    language       TEXT NOT NULL,
    article_type   TEXT CHECK (article_type IN
                     ('review','original','case_report','meta_analysis','letter','thesis','other')),
    doi            TEXT UNIQUE,
    pmid           TEXT UNIQUE,
    local_ids      JSONB,
    first_page     TEXT, last_page TEXT, page_range TEXT,
    pub_year       INT, pub_date DATE,
    fulltext_url   TEXT,
    license        TEXT,
    source_id      INT NOT NULL REFERENCES source(id),
    provenance     JSONB,
    tsv_search     TSVECTOR,
    created_at     TIMESTAMPTZ DEFAULT now(),
    updated_at     TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS article_title_tr (
    article_id BIGINT REFERENCES article(id) ON DELETE CASCADE,
    language   TEXT NOT NULL,
    title      TEXT NOT NULL,
    source     TEXT CHECK (source IN ('journal','machine','human')),
    PRIMARY KEY (article_id, language)
);

CREATE TABLE IF NOT EXISTS article_abstract (
    article_id BIGINT REFERENCES article(id) ON DELETE CASCADE,
    language   TEXT NOT NULL,
    text       TEXT NOT NULL,
    PRIMARY KEY (article_id, language)
);

CREATE TABLE IF NOT EXISTS author (
    id              SERIAL PRIMARY KEY,
    orcid           TEXT UNIQUE,
    full_name       TEXT NOT NULL,
    normalized_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS institution (
    id          SERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    country_id  INT REFERENCES country(id),
    grid_ror_id TEXT UNIQUE
);

CREATE TABLE IF NOT EXISTS article_author (
    article_id     BIGINT REFERENCES article(id) ON DELETE CASCADE,
    author_id      INT REFERENCES author(id),
    institution_id INT REFERENCES institution(id),
    position       INT NOT NULL,
    affiliation_raw TEXT,
    corresponding  BOOLEAN DEFAULT false,
    PRIMARY KEY (article_id, author_id, position)
);

CREATE TABLE IF NOT EXISTS concept (
    id           SERIAL PRIMARY KEY,
    ontology     TEXT NOT NULL,
    code         TEXT NOT NULL,
    label_en     TEXT, label_fr TEXT,
    concept_type TEXT NOT NULL CHECK (concept_type IN
                   ('disease','symptom','drug','intervention','pathogen','species','population')),
    UNIQUE (ontology, code)
);

CREATE TABLE IF NOT EXISTS article_concept (
    article_id     BIGINT REFERENCES article(id) ON DELETE CASCADE,
    concept_id     INT REFERENCES concept(id),
    extracted_from TEXT CHECK (extracted_from IN ('title','abstract','keywords','fulltext')),
    method         TEXT CHECK (method IN ('automated','human_validated')),
    confidence     REAL,
    PRIMARY KEY (article_id, concept_id)
);

CREATE TABLE IF NOT EXISTS keyword (
    id         SERIAL PRIMARY KEY,
    label      TEXT NOT NULL,
    vocabulary TEXT CHECK (vocabulary IN ('author','mesh','mash_africa') OR vocabulary IS NULL),
    UNIQUE (label, vocabulary)
);

CREATE TABLE IF NOT EXISTS article_keyword (
    article_id BIGINT REFERENCES article(id) ON DELETE CASCADE,
    keyword_id INT REFERENCES keyword(id),
    PRIMARY KEY (article_id, keyword_id)
);

CREATE TABLE IF NOT EXISTS article_country (
    article_id BIGINT REFERENCES article(id) ON DELETE CASCADE,
    country_id INT REFERENCES country(id),
    role       TEXT CHECK (role IN ('study','journal','author_affiliation','collaboration')),
    PRIMARY KEY (article_id, country_id, role)
);

CREATE TABLE IF NOT EXISTS file (
    id          BIGSERIAL PRIMARY KEY,
    article_id  BIGINT REFERENCES article(id),
    kind        TEXT CHECK (kind IN ('pdf','extracted_text')),
    storage_key TEXT NOT NULL,
    license     TEXT NOT NULL,
    sha256      TEXT,
    created_at  TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS article_collaboration (
    article_id BIGINT REFERENCES article(id) ON DELETE CASCADE,
    country_a  INT REFERENCES country(id),
    country_b  INT REFERENCES country(id),
    PRIMARY KEY (article_id, country_a, country_b)
);

CREATE TABLE IF NOT EXISTS article_citation (
    citing_id   BIGINT REFERENCES article(id) ON DELETE CASCADE,
    cited_id    BIGINT REFERENCES article(id) ON DELETE CASCADE,
    PRIMARY KEY (citing_id, cited_id)
);

-- ---------- Utilisateurs, alertes, bibliothèque, NER humain ----------

CREATE TABLE IF NOT EXISTS app_user (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email                 TEXT UNIQUE NOT NULL,
    password_hash         TEXT,
    display_name          TEXT,
    locale                TEXT DEFAULT 'fr',
    role                  TEXT CHECK (role IN ('visitor','researcher','editor','admin'))
                            DEFAULT 'visitor',
    orcid                 TEXT,
    gdpr_consent_at       TIMESTAMPTZ,
    gdpr_consent_version  TEXT,
    created_at            TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS saved_search (
    id             BIGSERIAL PRIMARY KEY,
    user_id        UUID REFERENCES app_user(id),
    name           TEXT,
    query_json     JSONB NOT NULL,
    alert_enabled  BOOLEAN DEFAULT false,
    alert_frequency TEXT CHECK (alert_frequency IN ('daily','weekly') OR alert_frequency IS NULL),
    last_notified_at TIMESTAMPTZ,
    created_at     TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS search_history (
    id          BIGSERIAL PRIMARY KEY,
    user_id     UUID REFERENCES app_user(id),
    query_json  JSONB NOT NULL,
    executed_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS alert_log (
    id              BIGSERIAL PRIMARY KEY,
    saved_search_id BIGINT REFERENCES saved_search(id),
    article_id      BIGINT REFERENCES article(id),
    notified_at     TIMESTAMPTZ DEFAULT now(),
    UNIQUE (saved_search_id, article_id)
);

CREATE TABLE IF NOT EXISTS library_item (
    user_id     UUID REFERENCES app_user(id),
    article_id  BIGINT REFERENCES article(id),
    tags        TEXT[],
    note        TEXT,
    is_favorite BOOLEAN DEFAULT true,
    collection  TEXT,
    PRIMARY KEY (user_id, article_id)
);

CREATE TABLE IF NOT EXISTS annotation (
    id           BIGSERIAL PRIMARY KEY,
    article_id   BIGINT REFERENCES article(id),
    field        TEXT CHECK (field IN ('title','abstract','keywords')),
    start_offset INT, end_offset INT,
    text         TEXT NOT NULL,
    concept_id   INT REFERENCES concept(id),
    annotator_id UUID REFERENCES app_user(id),
    status       TEXT CHECK (status IN ('validated','corrected','rejected')),
    created_at   TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ingestion_run (
    id          BIGSERIAL PRIMARY KEY,
    source_id   INT REFERENCES source(id),
    started_at  TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    status      TEXT CHECK (status IN ('running','success','partial','failed')),
    stats       JSONB
);

CREATE TABLE IF NOT EXISTS ingestion_log (
    id          BIGSERIAL PRIMARY KEY,
    run_id      BIGINT REFERENCES ingestion_run(id),
    level       TEXT,
    article_doi TEXT,
    message     TEXT,
    payload     JSONB,
    ts          TIMESTAMPTZ DEFAULT now()
);

-- ---------- Index et helpers ----------

CREATE INDEX IF NOT EXISTS idx_article_pub_year   ON article(pub_year);
CREATE INDEX IF NOT EXISTS idx_article_issue      ON article(issue_id);
CREATE INDEX IF NOT EXISTS idx_article_language   ON article(language);
CREATE INDEX IF NOT EXISTS idx_journal_country    ON journal(country_id);
CREATE INDEX IF NOT EXISTS idx_author_norm        ON author(normalized_name);
CREATE INDEX IF NOT EXISTS idx_concept_type       ON concept(concept_type);
CREATE INDEX IF NOT EXISTS idx_ingestion_run_src  ON ingestion_run(source_id, started_at DESC);

CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE INDEX IF NOT EXISTS idx_article_title_trgm ON article USING gin (title_original gin_trgm_ops);

COMMIT;
