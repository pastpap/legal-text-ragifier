"""
core/rag_engine.py

GraphRAG engine for EU AI Act compliance analysis.

Retrieval strategy (two-stage):
  Stage 1 — Vector similarity search (Neo4jVector + nomic-embed-text)
             Finds the top-k most semantically relevant articles.
  Stage 2 — Graph expansion (Cypher REFERENCES traversal)
             For each retrieved article, pulls in its 1-hop referenced
             neighbours to provide full legal cross-reference context.

The combined context is fed to a local Gemma model (via Ollama) with a
strict legal citation prompt.

Every returned result includes a `sources` list with:
  celex, article_number, title, official_url, version_date
ensuring full traceability back to the official EUR-Lex text.
"""

import logging
import os
import time
from typing import Optional

from dotenv import load_dotenv
from langchain_community.embeddings import OllamaEmbeddings
from langchain_community.llms import Ollama
from langchain_community.vectorstores import Neo4jVector
from langchain_core.output_parsers import StrOutputParser
from neo4j import GraphDatabase, Driver

from core.prompts import LEGAL_ANALYSIS_PROMPT, enrich_query, format_context

load_dotenv()
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ── Configuration ─────────────────────────────────────────────────────────────

NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USERNAME = os.getenv("NEO4J_USERNAME", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "ethicflow2024")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_LLM_MODEL = os.getenv("OLLAMA_LLM_MODEL", "gemma3:4b")
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")

# Number of articles returned by the initial vector search
VECTOR_TOP_K = 7

# Maximum articles passed to the LLM in Stage 3
# gemma4:e4b has 128K context — no need for tight cap, but 10 keeps responses focused
LLM_CONTEXT_MAX_ARTICLES = 10


# ── Graph expansion query ─────────────────────────────────────────────────────

_KEYWORD_SEARCH_QUERY = """
MATCH (a:Article)
WHERE any(term IN $terms WHERE toLower(a.text) CONTAINS toLower(term))
RETURN a.article_number AS article_number, a.celex AS celex
LIMIT $limit
"""

_EXPAND_QUERY = """
MATCH (a:Article {article_number: $article_number, celex: $celex})
OPTIONAL MATCH (a)-[:REFERENCES]->(ref:Article)
RETURN
  a.celex            AS celex,
  a.article_number   AS article_number,
  a.title            AS title,
  a.text             AS text,
  a.official_url     AS official_url,
  a.version_date     AS version_date,
  collect({
    celex:          ref.celex,
    article_number: ref.article_number,
    title:          ref.title,
    text:           ref.text,
    official_url:   ref.official_url,
    version_date:   ref.version_date
  }) AS referenced_articles
"""


# ── Engine ────────────────────────────────────────────────────────────────────

class GraphRAGEngine:
    """
    Orchestrates vector retrieval, graph expansion, and LLM synthesis
    for EU AI Act compliance questions.
    """

    def __init__(self) -> None:
        self._llm: Optional[Ollama] = None
        self._embeddings: Optional[OllamaEmbeddings] = None
        self._vector_store: Optional[Neo4jVector] = None
        self._driver: Optional[Driver] = None
        self._initialized = False

    # ── Initialisation ────────────────────────────────────────────────────────

    def initialize(self) -> None:
        """
        Set up LLM, embeddings, Neo4j vector store, and graph driver.
        Must be called once before `analyze()`.

        The vector store call will compute and persist embeddings for any
        Article node that does not yet have an `embedding` property.
        """
        logger.info("Initialising GraphRAG engine…")

        self._llm = Ollama(
            model=OLLAMA_LLM_MODEL,
            base_url=OLLAMA_BASE_URL,
            temperature=0.1,  # low temperature for legal precision
        )

        self._embeddings = OllamaEmbeddings(
            model=OLLAMA_EMBED_MODEL,
            base_url=OLLAMA_BASE_URL,
        )

        self._driver = GraphDatabase.driver(
            NEO4J_URI, auth=(NEO4J_USERNAME, NEO4J_PASSWORD)
        )

        logger.info(
            "Connecting Neo4jVector store (node: Article, embed model: %s)…",
            OLLAMA_EMBED_MODEL,
        )
        # from_existing_graph computes + stores embeddings on first run,
        # then reuses them on subsequent calls.
        self._vector_store = Neo4jVector.from_existing_graph(
            embedding=self._embeddings,
            url=NEO4J_URI,
            username=NEO4J_USERNAME,
            password=NEO4J_PASSWORD,
            node_label="Article",
            text_node_properties=["article_number", "title", "text"],
            embedding_node_property="embedding",
        )

        self._initialized = True
        logger.info("GraphRAG engine ready.")

    def _require_initialized(self) -> None:
        if not self._initialized:
            raise RuntimeError(
                "GraphRAGEngine.initialize() must be called before analyze()."
            )

    # ── Stage 1: Query enrichment ─────────────────────────────────────────────

    def _enrich_query(self, task_description: str) -> tuple[str, list[str]]:
        """
        Expand the user query with EU AI Act legal terminology using a keyword
        dictionary. Returns the enriched query string and a list of individual
        search terms for the Cypher keyword fallback.
        """
        enriched, terms = enrich_query(task_description)
        if enriched != task_description:
            logger.info("Query enriched. Keyword fallback terms: %s", terms)
        return enriched, terms

    # ── Stage 1b: Keyword text search fallback ────────────────────────────────

    def _keyword_search(self, terms: list[str], limit: int = 3) -> list[dict]:
        """
        Cypher text search: find articles whose text contains any of the given
        terms. Used as a hybrid fallback alongside vector similarity search to
        ensure key articles (e.g. Article 5 on prohibited practices) are found
        even when their embeddings rank poorly due to topic dilution.
        """
        if not terms:
            return []
        with self._driver.session() as session:
            result = session.run(
                _KEYWORD_SEARCH_QUERY,
                terms=terms,
                limit=limit,
            )
            rows = [{"article_number": r["article_number"], "celex": r["celex"]}
                    for r in result]
        logger.info("Keyword search found %d articles: %s",
                    len(rows), [r["article_number"] for r in rows])
        return rows

    # ── Stage 2: Graph expansion ──────────────────────────────────────────────

    def _expand_article(self, article_number: str, celex: str) -> list[dict]:
        """
        Retrieve an article and its 1-hop REFERENCES neighbours from Neo4j.
        Returns a flat list of article dicts (primary first, then refs).
        """
        with self._driver.session() as session:
            result = session.run(
                _EXPAND_QUERY,
                article_number=article_number,
                celex=celex,
            )
            record = result.single()

        if record is None:
            logger.warning("No record found for %s (CELEX %s).", article_number, celex)
            return []

        primary = {
            "celex": record["celex"],
            "article_number": record["article_number"],
            "title": record["title"],
            "text": record["text"],
            "official_url": record["official_url"],
            "version_date": record["version_date"],
        }

        # Filter out null refs (article with no outgoing REFERENCES edges)
        refs = [
            r for r in record["referenced_articles"]
            if r.get("celex") and r.get("article_number")
        ]

        return [primary, *refs]

    # ── Public API ────────────────────────────────────────────────────────────

    def analyze(
        self,
        task_description: str,
        context: Optional[str] = None,
    ) -> dict:
        """
        Analyse an AI system description for EU AI Act compliance.

        Args:
            task_description: Description of the AI system or use-case.
            context:          Optional additional context.

        Returns:
            Dict with keys: answer, sources, model, version_date.
        """
        self._require_initialized()

        query = task_description
        if context:
            query = f"{task_description}\n\nAdditional context: {context}"

        # ── Stage 1: Query enrichment + vector similarity search ──────────────
        logger.info("Stage 1: Enriching query with EU AI Act terminology…")
        search_query, keyword_terms = self._enrich_query(query)

        logger.info("Stage 1: Vector similarity search (top %d)…", VECTOR_TOP_K)
        docs = self._vector_store.similarity_search(search_query, k=VECTOR_TOP_K)
        logger.info("Retrieved %d documents from vector store.", len(docs))

        # ── Stage 1b: Keyword text search (hybrid fallback) ───────────────────
        keyword_stubs = self._keyword_search(keyword_terms, limit=3)

        # ── Stage 2: Graph expansion ──────────────────────────────────────────
        logger.info("Stage 2: Expanding via REFERENCES edges…")
        all_articles: list[dict] = []
        seen: set[tuple[str, str]] = set()

        for doc in docs:
            celex = doc.metadata.get("celex")

            # article_number is in text_node_properties → lives in page_content,
            # not in metadata. Parse it out from the structured text block.
            article_number = doc.metadata.get("article_number")
            if not article_number:
                import re as _re
                m = _re.search(r"^article_number:\s*(.+)$", doc.page_content, _re.MULTILINE)
                article_number = m.group(1).strip() if m else None

            if not article_number or not celex:
                logger.debug("Skipping doc with incomplete metadata: %s", doc.metadata)
                continue

            if (article_number, celex) in seen:
                continue

            expanded = self._expand_article(article_number, celex)
            for art in expanded:
                key = (art["article_number"], art["celex"])
                if key not in seen:
                    seen.add(key)
                    all_articles.append(art)

        # Merge keyword-search results (prepended so they appear in Stage 3 context)
        keyword_articles: list[dict] = []
        for stub in keyword_stubs:
            key = (stub["article_number"], stub["celex"])
            if key not in seen:
                expanded = self._expand_article(stub["article_number"], stub["celex"])
                for art in expanded:
                    akey = (art["article_number"], art["celex"])
                    if akey not in seen:
                        seen.add(akey)
                        keyword_articles.append(art)
        # Keyword hits are prepended: they are direct text matches, likely most relevant
        all_articles = keyword_articles + all_articles

        logger.info(
            "Total articles in context after expansion: %d", len(all_articles)
        )

        if not all_articles:
            logger.warning("No articles found. Returning empty-context response.")
            return {
                "answer": (
                    "No relevant articles were found in the knowledge graph. "
                    "Please ensure the ingestion pipeline has been run."
                ),
                "sources": [],
                "model": OLLAMA_LLM_MODEL,
                "version_date": "unknown",
            }

        # ── Stage 3: LLM synthesis ────────────────────────────────────────────
        # Cap context to avoid overwhelming gemma:2b; Stage 1 articles (direct
        # vector matches) are ordered first and are the most relevant.
        llm_articles = all_articles[:LLM_CONTEXT_MAX_ARTICLES]
        logger.info("Stage 3: Running LLM synthesis with %s (%d articles)…",
                    OLLAMA_LLM_MODEL, len(llm_articles))
        context_text = format_context(llm_articles)

        chain = LEGAL_ANALYSIS_PROMPT | self._llm | StrOutputParser()

        start = time.monotonic()
        answer = chain.invoke({"context": context_text, "question": task_description})
        elapsed = time.monotonic() - start
        logger.info("LLM synthesis completed in %.1fs.", elapsed)

        # ── Build structured sources ──────────────────────────────────────────
        sources = [
            {
                "celex": art["celex"],
                "article_number": art["article_number"],
                "title": art.get("title"),
                "official_url": art["official_url"],
            }
            for art in all_articles
            if art.get("celex") and art.get("official_url")
        ]

        version_date = all_articles[0].get("version_date", "unknown")

        return {
            "answer": answer,
            "sources": sources,
            "model": OLLAMA_LLM_MODEL,
            "version_date": version_date,
        }

    # ── Health checks ─────────────────────────────────────────────────────────

    def check_neo4j(self) -> bool:
        """Return True if Neo4j is reachable and has Article nodes."""
        try:
            with self._driver.session() as session:
                result = session.run("MATCH (a:Article) RETURN count(a) AS n LIMIT 1")
                record = result.single()
                count = record["n"] if record else 0
            logger.debug("Neo4j health check: %d Article nodes found.", count)
            return count > 0
        except Exception as exc:
            logger.error("Neo4j health check failed: %s", exc)
            return False

    def check_ollama(self) -> bool:
        """Return True if the Ollama HTTP API is reachable."""
        import requests as _requests
        try:
            resp = _requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
            return resp.status_code == 200
        except Exception as exc:
            logger.error("Ollama health check failed: %s", exc)
            return False

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def close(self) -> None:
        """Release Neo4j driver resources."""
        if self._driver:
            self._driver.close()
            logger.info("Neo4j driver closed.")


# ── Module-level singleton (used by FastAPI dependency injection) ──────────────

_engine: Optional[GraphRAGEngine] = None


def get_engine() -> GraphRAGEngine:
    """Return the module-level engine singleton, initialising it if needed."""
    global _engine
    if _engine is None:
        _engine = GraphRAGEngine()
        _engine.initialize()
    return _engine
