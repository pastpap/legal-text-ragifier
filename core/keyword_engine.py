"""
core/keyword_engine.py

Keyword + BM25 analysis engine for EU AI Act compliance.

This engine performs NO LLM inference. It uses:
  1. A BM25 full-text index over all 113 ingested articles
  2. The LEGAL_TERM_MAP keyword lookup from prompts.py (direct text match)
  3. Cypher keyword search against Neo4j as a secondary signal

Tradeoff vs local_llm strategy:
  Speed:   <100ms per query (vs 30–90s for gemma3:4b)
  Quality: Returns ranked articles + excerpts, no synthesised natural-language answer
  Ideal:   Interactive UIs, first-pass screening, high-volume or latency-sensitive deployments
"""

import logging
import os
from typing import Optional

from dotenv import load_dotenv
from neo4j import GraphDatabase, Driver

from core.prompts import enrich_query

load_dotenv()
logger = logging.getLogger(__name__)

NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USERNAME = os.getenv("NEO4J_USERNAME", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "ethicflow2024")

# Characters of article text to include as excerpt in the answer
EXCERPT_LENGTH = 500

_LOAD_ALL_ARTICLES_QUERY = """
MATCH (a:Article)
RETURN
  a.article_number AS article_number,
  a.title          AS title,
  a.text           AS text,
  a.celex          AS celex,
  a.official_url   AS official_url,
  a.version_date   AS version_date
ORDER BY a.article_number
"""

_CYPHER_KEYWORD_QUERY = """
MATCH (a:Article)
WHERE any(term IN $terms WHERE toLower(a.text) CONTAINS toLower(term))
RETURN a.article_number AS article_number, a.celex AS celex
LIMIT $limit
"""


class KeywordEngine:
    """
    Instant BM25 + keyword-map retrieval engine.
    No LLM — returns ranked articles with excerpts. <100ms per query.
    """

    def __init__(self) -> None:
        self._driver: Optional[Driver] = None
        self._articles: list[dict] = []
        self._bm25 = None  # BM25Okapi, built in initialize()
        self._initialized: bool = False

    # ── Initialisation ────────────────────────────────────────────────────────

    def initialize(self) -> None:
        logger.info("Initialising KeywordEngine…")
        self._driver = GraphDatabase.driver(
            NEO4J_URI, auth=(NEO4J_USERNAME, NEO4J_PASSWORD)
        )
        self._load_articles()
        self._build_bm25_index()
        self._initialized = True
        logger.info("KeywordEngine ready — %d articles indexed.", len(self._articles))

    def _load_articles(self) -> None:
        with self._driver.session() as session:
            result = session.run(_LOAD_ALL_ARTICLES_QUERY)
            self._articles = [dict(r) for r in result]
        logger.info("Loaded %d articles from Neo4j.", len(self._articles))

    def _build_bm25_index(self) -> None:
        try:
            from rank_bm25 import BM25Okapi
        except ImportError:
            raise RuntimeError(
                "rank-bm25 is required for the keyword strategy. "
                "Install it with: pip install rank-bm25"
            )
        tokenized = [
            (a.get("text", "") + " " + a.get("title", "")).lower().split()
            for a in self._articles
        ]
        self._bm25 = BM25Okapi(tokenized)
        logger.info("BM25 index built over %d articles.", len(self._articles))

    # ── Retrieval ─────────────────────────────────────────────────────────────

    def _cypher_keyword_search(self, terms: list[str], limit: int = 3) -> list[str]:
        """Return article_numbers that contain any of the given terms in their text."""
        if not terms:
            return []
        with self._driver.session() as session:
            result = session.run(_CYPHER_KEYWORD_QUERY, terms=terms, limit=limit)
            hits = [r["article_number"] for r in result]
        logger.info("Cypher keyword search found %d hits: %s", len(hits), hits)
        return hits

    # ── Public API ────────────────────────────────────────────────────────────

    def analyze(
        self,
        task_description: str,
        context: Optional[str] = None,
    ) -> dict:
        """
        Return ranked articles with excerpts. No LLM synthesis.

        Returns the same dict schema as GraphRAGEngine.analyze():
          answer, sources, model, version_date, strategy
        """
        if not self._initialized:
            raise RuntimeError("KeywordEngine.initialize() must be called first.")

        query = task_description
        if context:
            query = f"{task_description}\n\nAdditional context: {context}"

        enriched, keyword_terms = enrich_query(query)
        query_tokens = enriched.lower().split()

        # BM25 scoring over all articles
        scores = self._bm25.get_scores(query_tokens)
        top_indices = sorted(
            range(len(scores)), key=lambda i: scores[i], reverse=True
        )[:7]

        # Cypher exact keyword matches (highest precision — prepend)
        keyword_hits = set(self._cypher_keyword_search(keyword_terms, limit=3))

        # Merge: keyword exact hits first, then BM25 top-k
        seen: set[str] = set()
        ordered: list[dict] = []

        for a in self._articles:
            if a["article_number"] in keyword_hits and a["article_number"] not in seen:
                ordered.append(a)
                seen.add(a["article_number"])

        for i in top_indices:
            a = self._articles[i]
            if a["article_number"] not in seen:
                ordered.append(a)
                seen.add(a["article_number"])

        top_articles = ordered[:8]

        if not top_articles:
            return {
                "answer": "No relevant articles found in the EU AI Act for your query.",
                "sources": [],
                "model": "bm25+keyword",
                "version_date": "unknown",
                "strategy": "keyword",
            }

        answer = self._format_answer(task_description, top_articles)
        version_date = top_articles[0].get("version_date", "unknown")

        return {
            "answer": answer,
            "sources": [
                {
                    "celex": a["celex"],
                    "article_number": a["article_number"],
                    "title": a.get("title"),
                    "official_url": a["official_url"],
                }
                for a in top_articles
            ],
            "model": "bm25+keyword",
            "version_date": version_date,
            "strategy": "keyword",
        }

    def _format_answer(self, query: str, articles: list[dict]) -> str:
        lines = [
            "The following EU AI Act articles are most relevant to your query.\n"
            "_This response was generated using BM25 + keyword matching (no LLM synthesis)._\n"
        ]
        for art in articles:
            num = art.get("article_number", "Unknown")
            title = art.get("title") or ""
            text = art.get("text", "").strip()
            snippet = text[:EXCERPT_LENGTH].rstrip()
            if len(text) > EXCERPT_LENGTH:
                snippet += "…"
            header = f"**{num}**"
            if title:
                header += f" — {title}"
            lines.append(f"{header}\n{snippet}\n")
        return "\n".join(lines)

    # ── Health checks ─────────────────────────────────────────────────────────

    def check_neo4j(self) -> bool:
        try:
            with self._driver.session() as session:
                result = session.run("MATCH (a:Article) RETURN count(a) AS n LIMIT 1")
                record = result.single()
                return (record["n"] if record else 0) > 0
        except Exception as exc:
            logger.error("Neo4j health check failed: %s", exc)
            return False

    def check_ollama(self) -> bool:
        # Ollama is not required for the keyword strategy
        return True

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def close(self) -> None:
        if self._driver:
            self._driver.close()
            logger.info("KeywordEngine: Neo4j driver closed.")
