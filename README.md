# AfriBib — plateforme de recherche bibliographique en médecine biomédicale africaine

Squelette exécutable : API FastAPI + PostgreSQL + OpenSearch, ingestion hebdomadaire
Airflow (AJOL, AFRO/IMA, scienceafrique, enrichissement Crossref), pipeline NER,
et maquettes HTML des 4 écrans clés.

## Démarrage rapide (Docker)

```bash
cp .env.example .env
docker compose up -d --build
# 1. Le schéma SQL est appliqué automatiquement au premier démarrage PostgreSQL
# 2. API  : http://localhost:8000/docs
# 3. Airflow : http://localhost:8080 (admin / admin)
#    déclencher manuellement le DAG "afribib_weekly_ingestion"
```

## Structure

```
backend/
  sql/schema.sql            # schéma PostgreSQL complet (3NF, cf. conception)
  app/
    main.py                 # FastAPI (API v1)
    config.py / db.py
    models.py               # SQLAlchemy (miroir du schéma)
    schemas.py              # Pydantic (requêtes/réponses)
    api/routes_articles.py  # fiche article, recherche, facettes, exports, citations
    services/
      opensearch.py         # mapping index, DSL, facettes, traduction NL (à brancher)
      exporter.py           # RIS, BibTeX, CSV, JSON-LD, JATS, APA/Vancouver/Chicago
      dedup.py              # dédoublonnage 5 niveaux
      nlp/ner.py            # gazetteers Afrique + spaCy/sciSpaCy + résolution ontologie
ingestion/
  connectors/
    base.py                 # RawRecord + HTTP respectueux (robots.txt, rate-limit)
    oai_pmh.py              # client OAI-PMH 2.0 générique (resumptionToken)
    ajol.py                 # connecteur AJOL (détaillé, cf. conception §3)
    afro_ima.py             # connecteur Index Medicus Africain (GHL)
    scienceafrique.py       # connecteur annuaire scienceafrique.org
    crossref.py             # enrichissement DOI
  pipeline/transform.py     # normalisation -> upsert dédupliqué -> doc OpenSearch
  dags/afribib_weekly.py    # DAG Airflow hebdomadaire multi-sources
frontend/mockups/           # maquettes HTML : recherche, résultats, fiche, dashboard
```

## Points de conformité intégrés au code

- `check_robots_txt` exécuté avant chaque crawl (DAG), User-Agent identifié,
  1 req/s (`HttpMixin.REQUEST_INTERVAL`), respect de 503/Retry-After OAI-PMH.
- PDF téléchargé uniquement si `license` ∈ OA (liste `OA_LICENSES`) ;
  sinon seul le lien vers l'éditeur est conservé.
- Traçabilité : `ingestion_run` + `ingestion_log` (dashboard de supervision).
- Traductions marquées `source='machine'` (table `article_title_tr`).

## Étapes suivantes

1. Données de référence incluses et chargées automatiquement au premier `docker compose up` :
   - `backend/sql/seed_countries.sql` : 54 entités géographiques africaines (UN + Sahara occidental) avec noms FR/EN/PT et région ;
   - `backend/app/services/nlp/concepts_aliases.json` : 475 alias -> 188 concepts alignés (MeSH pour maladies/médicaments/symptômes/interventions/populations, NCBI Taxonomy pour les pathogènes). **Codes à valider** contre le MeSH Browser / NCBI Taxonomy avant production ; étendre via l'interface d'annotation.
2. Créer l'index OpenSearch (auto-create au premier POST /v1/search).
3. Brancher `translate_natural_query` (LLM/seq2seq) dans `services/opensearch.py`.
4. Charger les modèles NER lourds (scispaCy EN, CamemBERT FR) — le NER par dictionnaire (`DictionaryNER`) fonctionne déjà seul pour FR/EN.
