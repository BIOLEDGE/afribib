"""Exports bibliographiques : RIS, BibTeX, CSV, JSON-LD, XML JATS, citations APA/Vancouver/Chicago."""
import csv
import io
import xml.etree.ElementTree as ET
from typing import Any, Iterable


def _auth(article: dict) -> str:
    auths = article.get("authors") or []
    return auths[0]["full_name"] if auths else "Anon"


def _year(article: dict) -> str:
    return str(article.get("pub_year") or "")


# ---------------------------------------------------------------- RIS

def to_ris(articles: Iterable[dict]) -> str:
    out: list[str] = []
    for a in articles:
        lines = ["TY  - JOUR", f"TI  - {a['title_original']}"]
        for au in a.get("authors") or []:
            lines.append(f"AU  - {au['full_name']}")
        for ab_lang, ab in (a.get("abstracts") or {}).items():
            lines.append(f"AB  - {ab}")
        if a.get("journal_title"):
            lines.append(f"JO  - {a['journal_title']}")
        if a.get("volume"):
            lines.append(f"VL  - {a['volume']}")
        if a.get("fascicule"):
            lines.append(f"IP  - {a['fascicule']}")
        if a.get("pages"):
            lines.append(f"SP  - {a['pages']}")
        if a.get("doi"):
            lines.append(f"DO  - {a['doi']}")
        if a.get("pub_year"):
            lines.append(f"PY  - {a['pub_year']}")
        if a.get("language"):
            lines.append(f"LA  - {a['language']}")
        for kw in a.get("keywords") or []:
            lines.append(f"KW  - {kw}")
        if a.get("issn"):
            lines.append(f"SN  - {a['issn']}")
        if a.get("fulltext_url"):
            lines.append(f"UR  - {a['fulltext_url']}")
        lines.append("ER  - ")
        out.append("\n".join(lines))
    return "\n\n".join(out)


# ---------------------------------------------------------------- BibTeX

def _bibtex_key(a: dict) -> str:
    surname = _auth(a).split()[-1].lower()
    return f"{surname}{_year(a)}{a['id']}"


def to_bibtex(articles: Iterable[dict]) -> str:
    entries: list[str] = []
    for a in articles:
        fields = [
            ("title", a["title_original"]),
            ("author", " and ".join(au["full_name"] for au in a.get("authors") or [])),
            ("journal", a.get("journal_title") or ""),
            ("year", _year(a)),
            ("volume", a.get("volume") or ""),
            ("number", a.get("fascicule") or ""),
            ("pages", a.get("pages") or ""),
            ("doi", a.get("doi") or ""),
            ("issn", a.get("issn") or ""),
            ("language", a.get("language") or ""),
        ]
        body = ",\n  ".join(f"{k} = {{{v}}}" for k, v in fields if v)
        entries.append(f"@article{{{_bibtex_key(a)},\n  {body}\n}}")
    return "\n\n".join(entries)


# ---------------------------------------------------------------- CSV

CSV_COLUMNS = ["id", "title_original", "authors", "journal", "year", "volume", "issue",
               "pages", "doi", "pmid", "language", "article_type", "license",
               "countries", "keywords", "is_open_access", "fulltext_url"]


def to_csv(articles: Iterable[dict]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS)
    writer.writeheader()
    for a in articles:
        writer.writerow({
            "id": a["id"],
            "title_original": a["title_original"],
            "authors": "; ".join(au["full_name"] for au in a.get("authors") or []),
            "journal": a.get("journal_title") or "",
            "year": a.get("pub_year") or "",
            "volume": a.get("volume") or "",
            "issue": a.get("fascicule") or "",
            "pages": a.get("pages") or "",
            "doi": a.get("doi") or "",
            "pmid": a.get("pmid") or "",
            "language": a.get("language") or "",
            "article_type": a.get("article_type") or "",
            "license": a.get("license") or "",
            "countries": "; ".join(a.get("countries") or []),
            "keywords": "; ".join(a.get("keywords") or []),
            "is_open_access": a.get("is_open_access") or False,
            "fulltext_url": a.get("fulltext_url") or "",
        })
    return buf.getvalue()


# ---------------------------------------------------------------- JSON-LD / JATS

def to_jsonld(articles: Iterable[dict]) -> list[dict]:
    docs = []
    for a in articles:
        docs.append({
            "@context": "https://schema.org",
            "@type": "ScholarlyArticle",
            "headline": a["title_original"],
            "author": [{"@type": "Person", "name": au["full_name"],
                        "affiliation": au.get("institution")}
                       for au in a.get("authors") or []],
            "isPartOf": {"@type": "Periodical", "name": a.get("journal_title"),
                         "issn": a.get("issn")},
            "datePublished": _year(a),
            "inLanguage": a.get("language"),
            "identifier": [i for i in (f"doi:{a['doi']}" if a.get("doi") else None,
                                       f"pmid:{a['pmid']}" if a.get("pmid") else None) if i],
            "license": a.get("license"),
            "keywords": a.get("keywords"),
            "url": a.get("fulltext_url"),
        })
    return docs


def to_jats(articles: Iterable[dict]) -> str:
    ET.register_namespace("", "https://jats.nlm.nih.gov/publishing/1.3/")
    root = ET.Element("article", {"dtd-version": "1.3",
                                  "xmlns:xlink": "http://www.w3.org/1999/xlink"})
    front = ET.SubElement(root, "front")
    for a in articles:
        ET.SubElement(front, "article-meta")
    # Génération minimaliste : un <article> par notice est produit côté appelant si besoin.
    for a in articles:
        article_meta = ET.SubElement(root, "article-meta")
        title_group = ET.SubElement(article_meta, "title-group")
        t = ET.SubElement(title_group, "article-title")
        t.text = a["title_original"]
        contrib_group = ET.SubElement(article_meta, "contrib-group")
        for au in a.get("authors") or []:
            contrib = ET.SubElement(contrib_group, "contrib", {"contrib-type": "author"})
            name = ET.SubElement(contrib, "name")
            parts = au["full_name"].rsplit(" ", 1)
            ET.SubElement(name, "surname").text = parts[0]
            ET.SubElement(name, "given-names").text = parts[1] if len(parts) > 1 else ""
        if a.get("doi"):
            ET.SubElement(article_meta, "article-id",
                          {"pub-id-type": "doi"}).text = a["doi"]
    return ET.tostring(root, encoding="unicode")


# ---------------------------------------------------------------- Citations

def to_citation(article: dict, style: str) -> str:
    authors = ", ".join(au["full_name"] for au in article.get("authors") or []) or "Anon"
    title = article["title_original"]
    journal = article.get("journal_title") or ""
    year = _year(article)
    doi = f". https://doi.org/{article['doi']}" if article.get("doi") else ""
    vol = article.get("volume") or ""
    issue = f"({article['fascicule']})" if article.get("fascicule") else ""
    pages = article.get("pages") or ""

    if style == "apa":
        return (f"{authors} ({year}). {title}. {journal}"
                f"{', ' + vol if vol else ''}{issue}{', ' + pages if pages else ''}{doi}.")
    if style == "vancouver":
        return (f"{authors}. {title}. {journal}. {year}"
                f"{'; ' + vol if vol else ''}{issue}{': ' + pages if pages else ''}.{doi}")
    if style == "chicago":
        return (f"{authors}. \u201c{title}.\u201d {journal} {vol}{issue} ({year})"
                f"{': ' + pages if pages else ''}{doi}.")
    raise ValueError(f"style inconnu: {style}")
