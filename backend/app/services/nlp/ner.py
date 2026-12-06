"""Pipeline NER biomédical FR/EN + alignement ontologique.

Deux étages :
  1. Extraction : spaCy/sciSpaCy (EN) + gazetteers déterministes (pays, localités,
     populations, institutions) — tolérant à l'absence des modèles lourds.
  2. Normalisation : mapping vers MeSH / Disease Ontology / ChEBI / NCBI Taxonomy
     via dictionnaire d'alias (fichier concepts_aliases.json) puis désambiguïsation
     simple. L'alignement fin (embeddings bi-encodeurs) se branche dans
     ConceptResolver.resolve_embedding().
"""
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

ALIASES_PATH = Path(os.getenv("AFRIBIB_ALIASES", Path(__file__).parent / "concepts_aliases.json"))

AFRICAN_COUNTRIES = {
    # iso2: {en, fr, pt}  — sous-ensemble Afrique (étendu via GeoNames en V2)
    "SN": ("Senegal", "Sénégal", "Senegal"),
    "ML": ("Mali", "Mali", "Mali"),
    "BF": ("Burkina Faso", "Burkina Faso", "Burkina Faso"),
    "CI": ("Ivory Coast", "Côte d'Ivoire", "Costa do Marfim"),
    "NG": ("Nigeria", "Nigéria", "Nigéria"),
    "GH": ("Ghana", "Ghana", "Gana"),
    "CM": ("Cameroon", "Cameroun", "Camarões"),
    "KE": ("Kenya", "Kenya", "Quénia"),
    "TZ": ("Tanzania", "Tanzanie", "Tanzânia"),
    "ZA": ("South Africa", "Afrique du Sud", "África do Sul"),
    "ET": ("Ethiopia", "Éthiopie", "Etiópia"),
    "MA": ("Morocco", "Maroc", "Marrocos"),
    "DZ": ("Algeria", "Algérie", "Argélia"),
    "TN": ("Tunisia", "Tunisie", "Tunísia"),
    "EG": ("Egypt", "Égypte", "Egito"),
    "CD": ("DR Congo", "RD Congo", "RD Congo"),
    "UG": ("Uganda", "Ouganda", "Uganda"),
    "MZ": ("Mozambique", "Mozambique", "Moçambique"),
    "AO": ("Angola", "Angola", "Angola"),
    "MG": ("Madagascar", "Madagascar", "Madagáscar"),
    "NE": ("Niger", "Niger", "Níger"),
    "TD": ("Chad", "Tchad", "Chade"),
    "SD": ("Sudan", "Soudan", "Sudão"),
    "ZW": ("Zimbabwe", "Zimbabwe", "Zimbábue"),
    "ZM": ("Zambia", "Zambie", "Zâmbia"),
    "BW": ("Botswana", "Botswana", "Botsuana"),
    "GN": ("Guinea", "Guinée", "Guiné"),
    "BJ": ("Benin", "Bénin", "Benim"),
    "TG": ("Togo", "Togo", "Togo"),
    "RW": ("Rwanda", "Rwanda", "Ruanda"),
    "MW": ("Malawi", "Malawi", "Malaui"),
    "SL": ("Sierra Leone", "Sierra Leone", "Serra Leoa"),
    "LR": ("Liberia", "Libéria", "Libéria"),
    "MR": ("Mauritania", "Mauritanie", "Mauritânia"),
    "GA": ("Gabon", "Gabon", "Gabão"),
    "CG": ("Congo", "Congo", "Congo"),
}

POPULATION_PATTERNS = {
    "children_under5": r"(enfants? de moins de 5 ans|children under (?:five|5)|under-?fives?|crianças menores de 5 anos)",
    "children": r"\b(enfants?|children|crianças)\b",
    "neonates": r"\b(nouveau-?nés?|neonates?|newborns?|rec[eé]m-?nascidos?)\b",
    "pregnant_women": r"(femmes enceintes|pregnant wom(?:en|an)|gestantes)",
    "adolescents": r"\b(adolescents?|adolescentes)\b",
    "adults": r"\b(adultes?|adults?|adultos?)\b",
    "elderly": r"(personnes [aâ]g[eé]es|elderly|idosos?)",
    "hiv_positive": r"\b(PVVIH|people living with HIV|personas? vivendo com HIV)\b",
}

REGION_OF = {
    "SN": "west", "ML": "west", "BF": "west", "CI": "west", "NG": "west", "GH": "west",
    "BJ": "west", "TG": "west", "GN": "west", "SL": "west", "LR": "west", "MR": "west", "NE": "west",
    "CM": "central", "GA": "central", "CG": "central", "CD": "central", "TD": "central",
    "KE": "east", "TZ": "east", "ET": "east", "UG": "east", "RW": "east",
    "MA": "north", "DZ": "north", "TN": "north", "EG": "north",
    "ZA": "southern", "MZ": "southern", "AO": "central", "MG": "southern",
    "ZW": "southern", "ZM": "southern", "BW": "southern", "MW": "southern",
}


@dataclass
class Entity:
    text: str
    label: str
    start: int
    end: int
    ontology: str | None = None
    code: str | None = None
    confidence: float = 1.0
    concept_type: str | None = None


@dataclass
class NerResult:
    entities: list[Entity] = field(default_factory=list)
    countries_iso2: list[str] = field(default_factory=list)
    populations: list[str] = field(default_factory=list)


class GazetteerNER:
    """NER déterministe : pays africains (FR/EN/PT) + populations. Toujours actif."""

    def extract(self, text_in: str) -> NerResult:
        result = NerResult()
        lowered = text_in or ""
        for iso2, names in AFRICAN_COUNTRIES.items():
            for name in names:
                for m in re.finditer(re.escape(name), lowered, flags=re.IGNORECASE):
                    if any(m.start() < e.end and e.start < m.end()
                           for e in result.entities):
                        continue
                    result.entities.append(Entity(m.group(0), "COUNTRY", m.start(), m.end()))
                    if iso2 not in result.countries_iso2:
                        result.countries_iso2.append(iso2)
        pop_matches = []
        for pop_id, pattern in POPULATION_PATTERNS.items():
            for m in re.finditer(pattern, lowered, flags=re.IGNORECASE):
                pop_matches.append((m.start(), -m.end(), m, pop_id))
        for start, neg_end, m, pop_id in sorted(pop_matches):
            end = -neg_end
            if any(start < e.end and e.start < end for e in result.entities):
                continue
            result.entities.append(Entity(m.group(0), "POPULATION", start, end))
            if pop_id not in result.populations:
                result.populations.append(pop_id)
        return result


class DictionaryNER:
    """NER par dictionnaire : applique directement les alias ontologiques au texte.

    Couvre le français et l'anglais sans modèle lourd ; complémentaire de spaCy
    (qui détecte les entités hors dictionnaire). Correspondance par plus longue
    occurrence, insensible à la casse, frontières de mots.
    """

    MIN_TERM_LEN = 3

    def __init__(self) -> None:
        self._regex = None
        self._by_term = {}
        self.reload()

    def reload(self) -> None:
        self._by_term = {}
        if ALIASES_PATH.exists():
            self._by_term = {
                k.lower().strip(): v
                for k, v in json.loads(ALIASES_PATH.read_text(encoding="utf-8")).items()
                if len(k.strip()) >= self.MIN_TERM_LEN
            }
        if self._by_term:
            alternation = "|".join(
                re.escape(t) for t in sorted(self._by_term, key=len, reverse=True))
            self._regex = re.compile(
                rf"(?<!\w)({alternation})(?!\w)", flags=re.IGNORECASE)
        else:
            self._regex = None

    def extract(self, text_in: str) -> list[Entity]:
        if self._regex is None or not text_in:
            return []
        found: list[Entity] = []
        for m in self._regex.finditer(text_in):
            term = m.group(1).lower()
            info = self._by_term[term]
            if any(m.start() < e.end and e.start < m.end() for e in found):
                continue
            found.append(Entity(
                m.group(1), info.get("label_en") or m.group(1),
                m.start(), m.end(),
                ontology=info.get("ontology"), code=info.get("code"),
                concept_type=info.get("concept_type"), confidence=0.95))
        return found


class SciSpacyNER:
    """NER biomédical via spaCy/sciSpaCy. Désactivé proprement si modèle absent."""

    def __init__(self) -> None:
        self.nlp = None
        try:
            import spacy
            try:
                self.nlp = spacy.load("en_ner_bc5cdr_md")
            except OSError:
                try:
                    self.nlp = spacy.load("en_core_web_sm")
                except OSError:
                    self.nlp = None
        except ImportError:
            self.nlp = None

    LABEL_MAP = {
        "DISEASE": "disease", "CHEMICAL": "drug", "DRUG": "drug",
        "ORG": "institution", "PER": "author", "PERSON": "author",
        "LOC": "location", "GPE": "country",
    }

    def extract(self, text_in: str) -> list[Entity]:
        if self.nlp is None:
            return []
        doc = self.nlp(text_in or "")
        return [Entity(ent.text, self.LABEL_MAP.get(ent.label_, ent.label_),
                       ent.start_char, ent.end_char, confidence=0.8)
                for ent in doc.ents]


class ConceptResolver:
    """Alignement entité -> ontologie via dictionnaire d'alias."""

    def __init__(self) -> None:
        self.aliases: dict[str, dict] = {}
        if ALIASES_PATH.exists():
            self.aliases = json.loads(ALIASES_PATH.read_text(encoding="utf-8"))

    def resolve(self, entity: Entity) -> Entity:
        key = entity.text.lower().strip()
        hit = self.aliases.get(key)
        if hit:
            entity.ontology = hit["ontology"]
            entity.code = hit["code"]
            entity.label = hit.get("label_en") or entity.text
            entity.concept_type = hit.get("concept_type")
            entity.confidence = 1.0
        return entity


class NerPipeline:
    def __init__(self) -> None:
        self.gazetteer = GazetteerNER()
        self.dictionary = DictionaryNER()
        self.model = SciSpacyNER()
        self.resolver = ConceptResolver()

    def run(self, text_in: str) -> NerResult:
        result = self.gazetteer.extract(text_in)
        for ent in self.dictionary.extract(text_in):
            if not any(ent.start < e.end and e.start < ent.end for e in result.entities):
                result.entities.append(ent)
        for ent in self.model.extract(text_in):
            if not any(ent.start < e.end and e.start < ent.end for e in result.entities):
                result.entities.append(self.resolver.resolve(ent))
        result.entities = [self.resolver.resolve(e) for e in result.entities]
        return result


_pipeline: NerPipeline | None = None


def get_pipeline() -> NerPipeline:
    global _pipeline
    if _pipeline is None:
        _pipeline = NerPipeline()
    return _pipeline
