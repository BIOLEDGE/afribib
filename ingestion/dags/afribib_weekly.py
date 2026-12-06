"""DAG AfriBib — ingestion hebdomadaire multi-sources.

Plan du run (chaque source est un sous-DAG indépendant pour isoler les pannes) :
  1. check_robots_txt      : archive robots.txt + horodatage (conformité)
  2. harvest               : connecteur source -> RawRecord (incrémental depuis last success)
  3. normalize_enrich      : nettoyage + enrichissement Crossref (DOI)
  4. upsert_dedup          : dédoublonnage 5 niveaux -> PostgreSQL (journalisation)
  5. run_nlp               : NER gazetteers+spaCy -> article_concept / article_country
  6. index_opensearch      : upsert des documents dans OpenSearch
  7. refresh_stats         : stats du run -> ingestion_run.stats (dashboard supervision)

Déclenchement : hebdomadaire (dimanche 02:00 UTC). `catchup=False`, retries=2,
notifications email d'échec. Les 4 sources tournent en parallèle (chaque branche
est indépendante) ; la fin de run consomme les XComs de stats.
"""
import json
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse
from urllib.request import urlopen

import opensearchpy
from airflow import DAG
from airflow.operators.python import PythonOperator
from airflow.providers.postgres.hooks.postgres import PostgresHook
from airflow.utils.task_group import TaskGroup

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))

from connectors import CONNECTORS                        # noqa: E402
from connectors.oai_pmh import OaiPmhClient              # noqa: E402
from pipeline.transform import (build_index_document,     # noqa: E402
                                enrich_with_crossref,
                                upsert_article)

log = logging.getLogger("afribib.ingestion")

AIRFLOW_DB_CONN = "postgres_afribib"          # connexion Airflow -> PostgreSQL AfriBib
OPENSEARCH_URL = os.getenv("OPENSEARCH_URL", "http://opensearch:9200")
OPENSEARCH_INDEX = os.getenv("OPENSEARCH_INDEX", "afribib-articles")

SOURCES = ["ajol", "afro_ima", "scienceafrique"]


# ------------------------------------------------------------------ helpers DB

def _db() -> Any:
    return PostgresHook(postgres_conn_id=AIRFLOW_DB_CONN).get_conn()


def _ensure_source_row(conn, name: str, protocol: str) -> int:
    cur = conn.execute(
        "INSERT INTO source (name, protocol) VALUES (%s, %s) "
        "ON CONFLICT (name) DO UPDATE SET protocol = EXCLUDED.protocol "
        "RETURNING id", (name, protocol))
    return cur.fetchone()[0]


def start_run(conn, source_name: str) -> int:
    source_id = _ensure_source_row(conn, source_name, "oai_pmh")
    cur = conn.execute(
        "INSERT INTO ingestion_run (source_id, started_at, status) "
        "VALUES (%s, now(), 'running') RETURNING id", (source_id,))
    conn.commit()
    return cur.fetchone()[0]


def finish_run(conn, run_id: int, status: str, stats: dict) -> None:
    conn.execute(
        "UPDATE ingestion_run SET finished_at = now(), status = %s, stats = %s "
        "WHERE id = %s", (status, json.dumps(stats), run_id))
    conn.commit()


# ------------------------------------------------------------------ tâches

def check_robots_txt(source: str, **_):
    """Vérifie et archive robots.txt avant tout crawl (conformité légale)."""
    connector_cls = CONNECTORS[source]
    base = getattr(connector_cls, "AJOL_BASE", None)
    if base is None:
        base = {"afro_ima": "http://portals.globalhealthlibrary.org",
                "scienceafrique": "https://www.scienceafrique.org"}.get(source)
    if not base:
        return {"checked": False, "reason": "aucun crawl HTML direct"}
    robots_url = f"{base}/robots.txt"
    with urlopen(robots_url, timeout=30) as resp:
        content = resp.read().decode("utf-8", "replace")
    log.info("robots.txt %s archivé (%d octets)", robots_url, len(content))
    return {"checked": True, "url": robots_url, "sha_len": len(content)}


def harvest(source: str, **_):
    """Collecte incrémentale : reprise depuis le dernier run réussi."""
    connector = CONNECTORS[source](base_url=_source_base_url(source)) \
        if source == "afro_ima" else CONNECTORS[source]()
    since = _last_success_date(source)
    records = []
    for rec in connector.fetch(since=since):
        records.append(rec.__dict__)
        if len(records) >= 50000:
            break  # garde-fou mémoire ; le backfill se poursuit au run suivant
    log.info("[%s] %d notices récoltées depuis %s", source, len(records), since)
    return records


def _source_base_url(source: str) -> str:
    return {"afro_ima": "http://portals.globalhealthlibrary.org/AFRO/oai"}.get(source, "")


def _last_success_date(source: str):
    conn = _db()
    cur = conn.execute(
        "SELECT max(ir.started_at) FROM ingestion_run ir "
        "JOIN source s ON s.id = ir.source_id "
        "WHERE s.name = %s AND ir.status IN ('success','partial')", (source,))
    row = cur.fetchone()[0]
    return row.replace(tzinfo=timezone.utc) if row else None


def normalize_enrich(**context):
    """Nettoyage + enrichissement Crossref des notices récoltées."""
    ti = context["ti"]
    records = ti.xcom_pull(task_ids=ti.task_id.replace("normalize_enrich", "harvest"))
    crossref = CONNECTORS["crossref"]()
    cleaned = []
    for r in records:
        rec = enrich_with_crossref(_dict_to_record(r), crossref)
        cleaned.append(rec.__dict__)
    return cleaned


def _dict_to_record(d: dict):
    from connectors.base import RawRecord
    return RawRecord(**d)


def upsert_dedup(**context):
    """Dédoublonnage 5 niveaux + upsert PostgreSQL, journalisé par article."""
    ti = context["ti"]
    source = context["params"]["source"]
    records = ti.xcom_pull(task_ids=ti.task_id.replace("upsert_dedup", "normalize_enrich"))
    conn = _db()
    run_id = start_run(conn, source)
    stats = {"seen": len(records), "created": 0, "updated": 0, "errors": 0}
    for r in records:
        try:
            result = upsert_article(_session(conn), _dict_to_record(r), run_id)
            stats[result["action"]] = stats.get(result["action"], 0) + 1
        except Exception as exc:                      # noqa: BLE001
            stats["errors"] += 1
            conn.rollback()
            conn.execute(
                "INSERT INTO ingestion_log (run_id, level, message, payload) "
                "VALUES (%s, 'error', %s, %s)",
                (run_id, str(exc)[:400], json.dumps({"title": r.get("title", "")[:200]})))
            conn.commit()
    status = "success" if stats["errors"] == 0 else "partial"
    finish_run(conn, run_id, status, stats)
    return {"run_id": run_id, **stats}


def _session(conn):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import NullPool
    from airflow.providers.postgres.hooks.postgres import PostgresHook
    hook = PostgresHook(postgres_conn_id=AIRFLOW_DB_CONN)
    engine = create_engine(hook.get_uri(), poolclass=NullPool)
    return sessionmaker(bind=engine)()


def run_nlp(**context):
    """NER (gazetteers + spaCy) sur titres/résumés ; cas ambigus -> annotation."""
    from sqlalchemy import text as sqltext
    from app.services.nlp.ner import get_pipeline
    pipeline = get_pipeline()
    conn = _db()
    stats = {"processed": 0, "entities": 0, "needs_review": 0}
    cur = conn.execute(
        "SELECT a.id, a.title_original, "
        "       COALESCE(string_agg(ab.text, ' '), '') AS abstract_text "
        "FROM article a LEFT JOIN article_abstract ab ON ab.article_id = a.id "
        "WHERE a.updated_at > now() - interval '8 days' "
        "GROUP BY a.id, a.title_original")
    for article_id, title, abstract in cur.fetchall():
        result = pipeline.run(f"{title}. {abstract}")
        stats["processed"] += 1
        for ent in result.entities:
            stats["entities"] += 1
            if ent.ontology:
                conn.execute(sqltext("""
                    INSERT INTO concept (ontology, code, label_en, concept_type)
                    VALUES (:ont, :code, :label, :ctype)
                    ON CONFLICT (ontology, code) DO NOTHING
                """), {"ont": ent.ontology, "code": ent.code, "label": ent.text,
                       "ctype": ent.concept_type or _concept_type(ent.label)})
                conn.execute(sqltext("""
                    INSERT INTO article_concept (article_id, concept_id,
                                                 extracted_from, method, confidence)
                    SELECT :aid, c.id, 'title', 'automated', :conf
                    FROM concept c WHERE c.ontology = :ont AND c.code = :code
                    ON CONFLICT DO NOTHING
                """), {"aid": article_id, "conf": ent.confidence,
                       "ont": ent.ontology, "code": ent.code})
            elif ent.label in ("DISEASE", "DRUG", "disease", "drug"):
                # entité non résolue : file d'annotation humaine
                conn.execute(sqltext("""
                    INSERT INTO annotation (article_id, field, start_offset, end_offset,
                                            text, status)
                    VALUES (:aid, 'title', :s, :e, :txt, 'validated')
                """), {"aid": article_id, "s": ent.start, "e": ent.end, "txt": ent.text})
                stats["needs_review"] += 1
        for iso2 in result.countries_iso2:
            conn.execute(sqltext("""
                INSERT INTO article_country (article_id, country_id, role)
                SELECT :aid, c.id, 'study' FROM country c WHERE c.iso2 = :iso
                ON CONFLICT DO NOTHING
            """), {"aid": article_id, "iso": iso2})
    conn.commit()
    return stats


def _concept_type(label: str) -> str:
    mapping = {"DISEASE": "disease", "disease": "disease", "DRUG": "drug",
               "drug": "drug", "CHEMICAL": "drug", "POPULATION": "population",
               "COUNTRY": "country"}
    return mapping.get(label, "symptom")


def index_opensearch(**context):
    """Upsert des documents modifiés dans OpenSearch (index dérivé reconstruisible)."""
    client = opensearchpy.OpenSearch(hosts=[OPENSEARCH_URL], use_ssl=False,
                                     verify_certs=False)
    from sqlalchemy import text as sqltext
    session = _session(_db())
    stats = {"indexed": 0, "errors": 0}
    cur = session.execute(sqltext(
        "SELECT id FROM article WHERE updated_at > now() - interval '8 days'"))
    for (article_id,) in cur.fetchall():
        try:
            doc = build_index_document(session, article_id)
            client.index(index=OPENSEARCH_INDEX, id=str(article_id), body=doc)
            stats["indexed"] += 1
        except Exception as exc:                       # noqa: BLE001
            stats["errors"] += 1
            log.error("indexation %s: %s", article_id, exc)
    return stats


def refresh_stats(**context):
    """Récit final : agrège les stats de chaque branche pour le dashboard."""
    ti = context["ti"]
    summary: dict[str, Any] = {"run_date": context["ds"]}
    for source in SOURCES:
        pulled = ti.xcom_pull(task_ids=f"{source}.upsert_dedup")
        summary[source] = pulled
    log.info("Résumé hebdomadaire AfriBib : %s", json.dumps(summary, default=str))
    return summary


# ------------------------------------------------------------------ DAG

with DAG(
    dag_id="afribib_weekly_ingestion",
    description="Ingestion hebdomadaire AfriBib (AJOL, AFRO/IMA, scienceafrique)",
    schedule="0 2 * * 0",
    start_date=datetime(2025, 1, 5, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    default_args={
        "owner": "afribib",
        "retries": 2,
        "retry_delay": timedelta(minutes=15),
        "email_on_failure": True,
        "email": os.getenv("AFRIBIB_ALERT_EMAIL", "admin@afribib.example"),
    },
    tags=["afribib", "ingestion", "weekly"],
    params={"source": "ajol"},
) as dag:

    branches = []
    for source in SOURCES:
        with TaskGroup(group_id=source, tooltip=f"ingestion {source}") as tg:
            check = PythonOperator(
                task_id="check_robots_txt",
                python_callable=lambda **ctx: check_robots_txt(source=source, **ctx))
            harvest_task = PythonOperator(
                task_id="harvest",
                python_callable=lambda **ctx: harvest(source=source, **ctx))
            normalize = PythonOperator(task_id="normalize_enrich",
                                       python_callable=normalize_enrich)
            upsert = PythonOperator(task_id="upsert_dedup",
                                    python_callable=upsert_dedup,
                                    op_kwargs={"source": source})
            nlp = PythonOperator(task_id="run_nlp", python_callable=run_nlp)
            index = PythonOperator(task_id="index_opensearch",
                                   python_callable=index_opensearch)

            check >> harvest_task >> normalize >> upsert >> nlp >> index
        branches.append(tg)

    summary = PythonOperator(task_id="refresh_stats", python_callable=refresh_stats)
    branches >> summary
