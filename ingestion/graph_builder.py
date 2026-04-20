"""
ingestion/graph_builder.py

Parses EU AI Act XML (Formex / Akoma Ntoso) into a Neo4j knowledge graph.

Node schema (Article):
  celex          — consolidated CELEX identifier (e.g. 02024R1689-20240801)
  article_number — human-readable label   (e.g. "Article 6")
  title          — article heading (if present)
  text           — full article body text
  official_url   — direct EUR-Lex link
  version_date   — date of the consolidated version

Edge:
  (Article)-[:REFERENCES]->(Article)
  Created when article body text contains "Article X" cross-references.
"""

import logging
import os
import re
from pathlib import Path
from typing import Optional

from bs4 import BeautifulSoup, Tag
from dotenv import load_dotenv
from neo4j import GraphDatabase, Driver

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

# ── Neo4j connection ──────────────────────────────────────────────────────────
NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USERNAME = os.getenv("NEO4J_USERNAME", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "ethicflow2024")

# Cross-reference pattern: "Article 6", "Article 52a", "Articles 6 and 7"
ARTICLE_REF_PATTERN = re.compile(r"\bArticle[s]?\s+(\d+[a-z]?)", re.IGNORECASE)

OFFICIAL_URL_TEMPLATE = "https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:{celex}"

# nomic-embed-text has an 8192-token context window (~6000 chars).
# We concatenate article_number + title + text for embedding, so cap text at 3000 chars
# to stay well within the limit for any article.
MAX_EMBED_TEXT_CHARS = 3000


# ── Neo4j helpers ─────────────────────────────────────────────────────────────

def get_driver() -> Driver:
    return GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USERNAME, NEO4J_PASSWORD))


def ensure_constraints(driver: Driver) -> None:
    """Create uniqueness constraint and text index if they don't exist."""
    with driver.session() as session:
        session.run(
            "CREATE CONSTRAINT article_unique IF NOT EXISTS "
            "FOR (a:Article) REQUIRE (a.celex, a.article_number) IS UNIQUE"
        )
        logger.info("Neo4j constraints verified.")


def upsert_article(driver: Driver, props: dict) -> None:
    """MERGE an Article node so re-runs are idempotent."""
    cypher = """
    MERGE (a:Article {celex: $celex, article_number: $article_number})
    SET a.title        = $title,
        a.text         = $text,
        a.official_url = $official_url,
        a.version_date = $version_date
    """
    with driver.session() as session:
        session.run(cypher, **props)


def create_reference_edge(driver: Driver, from_num: str, to_num: str, celex: str) -> None:
    """Create a REFERENCES edge between two Article nodes (same CELEX version)."""
    cypher = """
    MATCH (a:Article {celex: $celex, article_number: $from_num})
    MATCH (b:Article {celex: $celex, article_number: $to_num})
    MERGE (a)-[:REFERENCES]->(b)
    """
    with driver.session() as session:
        session.run(cypher, celex=celex, from_num=from_num, to_num=to_num)


# ── XML parsing ───────────────────────────────────────────────────────────────

def _clean_text(tag: Tag) -> str:
    """Extract and normalise whitespace from a BeautifulSoup tag."""
    return re.sub(r"\s+", " ", tag.get_text(separator=" ")).strip()


def _parse_formex(soup: BeautifulSoup) -> list[dict]:
    """
    Parse Formex 4 XML (the legacy EUR-Lex format).
    Articles are wrapped in <ARTICLE> tags with a <TI.ART> title element.
    """
    articles = []
    for art_tag in soup.find_all("article"):
        num_tag = art_tag.find(["ti.art", "num"])
        heading_tag = art_tag.find(["sti.art", "heading"])

        raw_num = _clean_text(num_tag) if num_tag else None
        if not raw_num:
            continue

        # Normalise: "Article 6" or just "6" → "Article 6"
        if not raw_num.lower().startswith("article"):
            raw_num = f"Article {raw_num}"

        articles.append({
            "article_number": raw_num,
            "title": _clean_text(heading_tag) if heading_tag else None,
            "text": _clean_text(art_tag),
        })
    return articles


def _parse_akoma_ntoso(soup: BeautifulSoup) -> list[dict]:
    """
    Parse Akoma Ntoso XML (the modern EUR-Lex / LegalXML format).
    Articles are <article> tags with <num> and <heading> children.
    """
    articles = []
    for art_tag in soup.find_all("article"):
        num_tag = art_tag.find("num")
        heading_tag = art_tag.find("heading")

        raw_num = _clean_text(num_tag) if num_tag else None
        if not raw_num:
            continue

        if not raw_num.lower().startswith("article"):
            raw_num = f"Article {raw_num}"

        articles.append({
            "article_number": raw_num,
            "title": _clean_text(heading_tag) if heading_tag else None,
            "text": _clean_text(art_tag),
        })
    return articles


def _parse_xhtml(soup: BeautifulSoup) -> list[dict]:
    """
    Parse the XHTML format served by the EUR-Lex OJ English expression.

    Articles are in <div id="art_N"> elements:
      <p class="oj-ti-art">Article 1</p>
      <div class="eli-title"><p class="oj-sti-art">Subject matter</p></div>
      <div id="001.001"><p class="oj-normal">...</p></div>
    """
    articles = []
    for art_tag in soup.find_all("div", id=re.compile(r"^art_\d")):
        # Skip sub-elements like art_1.tit_1
        art_id = art_tag.get("id", "")
        if "." in art_id:
            continue

        num_tag = art_tag.find("p", class_="oj-ti-art")
        heading_tag = art_tag.find("p", class_="oj-sti-art")

        raw_num = _clean_text(num_tag) if num_tag else None
        if not raw_num:
            continue

        if not raw_num.lower().startswith("article"):
            raw_num = f"Article {raw_num}"

        articles.append({
            "article_number": raw_num,
            "title": _clean_text(heading_tag) if heading_tag else None,
            "text": _clean_text(art_tag),
        })
    return articles


def parse_xml(xml_path: Path) -> list[dict]:
    """
    Detect document format and parse articles.

    Supports:
      - XHTML (EUR-Lex OJ English expression, .xhtml extension or <html> root)
      - Akoma Ntoso XML (<akomaNtoso> root)
      - Formex XML (fallback, <article> tags)

    Returns a list of dicts with keys: article_number, title, text.
    """
    logger.info("Parsing document: %s", xml_path)
    content = xml_path.read_bytes()
    soup = BeautifulSoup(content, "xml")

    # ── XHTML (EUR-Lex OJ English expression) ────────────────────────────────
    if xml_path.suffix == ".xhtml" or soup.find("html"):
        logger.info("Detected XHTML format (EUR-Lex OJ expression).")
        soup_html = BeautifulSoup(content, "lxml")
        articles = _parse_xhtml(soup_html)
    elif soup.find("akomaNtoso") or soup.find("act"):
        logger.info("Detected Akoma Ntoso format.")
        articles = _parse_akoma_ntoso(soup)
    else:
        logger.info("Detected Formex format (fallback).")
        articles = _parse_formex(soup)

    if not articles:
        logger.warning("Structured parse found 0 articles. Trying XHTML fallback scan.")
        soup_html = BeautifulSoup(content, "lxml")
        articles = _parse_xhtml(soup_html)

    logger.info("Parsed %d articles from document.", len(articles))
    return articles


def detect_references(articles: list[dict]) -> dict[str, list[str]]:
    """
    Scan article text for cross-references ("Article X") patterns.
    Returns a dict mapping article_number → list of referenced article_numbers.
    """
    refs: dict[str, list[str]] = {}
    for art in articles:
        matches = ARTICLE_REF_PATTERN.findall(art["text"])
        unique_refs = list(dict.fromkeys(  # preserve order, deduplicate
            f"Article {m}" for m in matches
            if f"Article {m}" != art["article_number"]
        ))
        if unique_refs:
            refs[art["article_number"]] = unique_refs
    return refs


# ── Pipeline orchestration ────────────────────────────────────────────────────

def build_graph(
    xml_path: Path,
    celex: str,
    version_date: str,
    driver: Optional[Driver] = None,
) -> None:
    """
    Full pipeline: parse document (XHTML/XML) → upsert Article nodes → REFERENCES edges.

    Args:
        xml_path:     Path to the downloaded XHTML or XML file.
        celex:        CELEX identifier for this version.
        version_date: ISO date string (e.g. "2024-08-01").
        driver:       Neo4j driver; if None, one is created and closed here.
    """
    own_driver = driver is None
    if own_driver:
        driver = get_driver()

    try:
        ensure_constraints(driver)
        articles = parse_xml(xml_path)

        if not articles:
            logger.error("No articles parsed. Aborting graph build.")
            return

        official_url = OFFICIAL_URL_TEMPLATE.format(celex=celex)

        # ── Step 1: Upsert Article nodes ──────────────────────────────────────
        logger.info("Upserting %d Article nodes into Neo4j…", len(articles))
        for art in articles:
            text = art["text"]
            props = {
                "celex": celex,
                "article_number": art["article_number"],
                "title": art.get("title"),
                "text": text[:MAX_EMBED_TEXT_CHARS],
                "official_url": official_url,
                "version_date": version_date,
            }
            upsert_article(driver, props)

        logger.info("Article nodes written.")

        # ── Step 2: Create REFERENCES edges ───────────────────────────────────
        ref_map = detect_references(articles)
        known_articles = {a["article_number"] for a in articles}
        edge_count = 0

        for source_num, targets in ref_map.items():
            for target_num in targets:
                if target_num in known_articles:
                    create_reference_edge(driver, source_num, target_num, celex)
                    edge_count += 1

        logger.info("Created %d REFERENCES edges.", edge_count)
        logger.info("Graph build complete for CELEX %s.", celex)

    finally:
        if own_driver:
            driver.close()


if __name__ == "__main__":
    import sys
    from ingestion.update_checker import fetch_latest_consolidated_version
    from ingestion.eurlex_client import fetch_document, extract_version_date

    version = fetch_latest_consolidated_version()
    if not version:
        print("Could not determine CELEX. Exiting.")
        sys.exit(1)

    xml_path, metadata = fetch_document(version.celex)
    if not xml_path:
        print("XML download failed. Exiting.")
        sys.exit(1)

    version_date = extract_version_date(metadata or {}, version.celex)
    logger.info("Building graph for %s (version date: %s)", version.celex, version_date)

    build_graph(xml_path=xml_path, celex=version.celex, version_date=version_date)
    print("Graph build complete.")
