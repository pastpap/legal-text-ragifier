"""
core/external_engine.py

External API analysis engine for EU AI Act compliance.

Uses the same two-stage retrieval pipeline as GraphRAGEngine
(Neo4jVector + BM25 keyword search + REFERENCES graph expansion)
but delegates LLM synthesis to an external API instead of local Ollama.

Supported providers (set LLM_PROVIDER env var):
  openai            — OpenAI API (gpt-4o-mini, gpt-4o, etc.)
  openai_compatible — Any OpenAI-compatible endpoint (Mistral, Groq, Together AI, etc.)
                      Set LLM_API_BASE to the provider's base URL.
  anthropic         — Anthropic API (claude-3-haiku, claude-sonnet, etc.)
                      Requires: pip install langchain-anthropic

Required env vars:
  LLM_PROVIDER   — openai | openai_compatible | anthropic
  LLM_API_KEY    — API key for the chosen provider
  LLM_MODEL      — model name (e.g. gpt-4o-mini, claude-3-haiku-20240307)
  LLM_API_BASE   — custom base URL (openai_compatible only)

Note: embeddings still use local Ollama (nomic-embed-text) for vector retrieval.
"""

import logging
import os
import re
import time
from typing import Optional

from dotenv import load_dotenv
from langchain_community.embeddings import OllamaEmbeddings
from langchain_community.vectorstores import Neo4jVector
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from neo4j import GraphDatabase, Driver

from core.prompts import LEGAL_ANALYSIS_TEMPLATE, enrich_query, format_context

load_dotenv()
logger = logging.getLogger(__name__)

# Neo4j connection
NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USERNAME = os.getenv("NEO4J_USERNAME", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "ethicflow2024")

# Local Ollama embeddings (still used for vector retrieval even in external_api mode)
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")

# External LLM configuration
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "openai")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_API_BASE = os.getenv("LLM_API_BASE", "")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")

VECTOR_TOP_K = 7
LLM_CONTEXT_MAX_ARTICLES = 10

# Wrap the shared legal analysis template in a chat prompt format
_LEGAL_CHAT_PROMPT = ChatPromptTemplate.from_messages([
    ("human", LEGAL_ANALYSIS_TEMPLATE),
])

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


def _create_llm():
    """Instantiate the external LLM based on LLM_PROVIDER env var."""
    provider = LLM_PROVIDER.lower()

    if provider in ("openai", "openai_compatible"):
        try:
            from langchain_openai import ChatOpenAI
        except ImportError:
            raise RuntimeError(
                "langchain-openai is required for external_api strategy. "
                "Install it with: pip install langchain-openai"
            )
        kwargs: dict = {
            "model": LLM_MODEL,
            "api_key": LLM_API_KEY or None,
            "temperature": 0.1,
        }
        if LLM_API_BASE:
            kwargs["base_url"] = LLM_API_BASE
        logger.info("External LLM: %s/%s (base: %s)", provider, LLM_MODEL, LLM_API_BASE or "default")
        return ChatOpenAI(**kwargs)

    elif provider == "anthropic":
        try:
            from langchain_anthropic import ChatAnthropic
        except ImportError:
            raise RuntimeError(
                "langchain-anthropic is required for Anthropic provider. "
                "Install it with: pip install langchain-anthropic"
            )
        logger.info("External LLM: anthropic/%s", LLM_MODEL)
        return ChatAnthropic(
            model=LLM_MODEL,
            api_key=LLM_API_KEY or None,
            temperature=0.1,
        )

    else:
        raise ValueError(
            f"Unknown LLM_PROVIDER '{provider}'. "
            "Supported values: openai, openai_compatible, anthropic"
        )


class ExternalAPIEngine:
    """
    GraphRAG engine using an external API for LLM synthesis.

    Retrieval (Stage 1 vector + Stage 1b keyword + Stage 2 graph expansion)
    is identical to GraphRAGEngine; only Stage 3 LLM synthesis differs.
    """

    def __init__(self) -> None:
        self._llm = None
        self._embeddings: Optional[OllamaEmbeddings] = None
        self._vector_store: Optional[Neo4jVector] = None
        self._driver: Optional[Driver] = None
        self._initialized: bool = False

    # ── Initialisation ────────────────────────────────────────────────────────

    def initialize(self) -> None:
        logger.info(
            "Initialising ExternalAPIEngine (provider: %s, model: %s)…",
            LLM_PROVIDER, LLM_MODEL,
        )
        self._llm = _create_llm()

        self._embeddings = OllamaEmbeddings(
            model=OLLAMA_EMBED_MODEL,
            base_url=OLLAMA_BASE_URL,
        )
        self._driver = GraphDatabase.driver(
            NEO4J_URI, auth=(NEO4J_USERNAME, NEO4J_PASSWORD)
        )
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
        logger.info("ExternalAPIEngine ready.")

    # ── Retrieval helpers (mirrored from GraphRAGEngine) ──────────────────────

    def _keyword_search(self, terms: list[str], limit: int = 3) -> list[dict]:
        if not terms:
            return []
        with self._driver.session() as session:
            result = session.run(_KEYWORD_SEARCH_QUERY, terms=terms, limit=limit)
            rows = [{"article_number": r["article_number"], "celex": r["celex"]}
                    for r in result]
        logger.info("Keyword search found %d articles: %s",
                    len(rows), [r["article_number"] for r in rows])
        return rows

    def _expand_article(self, article_number: str, celex: str) -> list[dict]:
        with self._driver.session() as session:
            result = session.run(_EXPAND_QUERY, article_number=article_number, celex=celex)
            record = result.single()
        if record is None:
            return []
        primary = {
            "celex": record["celex"],
            "article_number": record["article_number"],
            "title": record["title"],
            "text": record["text"],
            "official_url": record["official_url"],
            "version_date": record["version_date"],
        }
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
        if not self._initialized:
            raise RuntimeError("ExternalAPIEngine.initialize() must be called first.")

        query = task_description
        if context:
            query = f"{task_description}\n\nAdditional context: {context}"

        # Stage 1 — Vector similarity + query enrichment
        logger.info("Stage 1: Query enrichment + vector search (top %d)…", VECTOR_TOP_K)
        search_query, keyword_terms = enrich_query(query)
        docs = self._vector_store.similarity_search(search_query, k=VECTOR_TOP_K)

        # Stage 1b — Cypher keyword fallback
        keyword_stubs = self._keyword_search(keyword_terms, limit=3)

        # Stage 2 — Graph expansion
        logger.info("Stage 2: Expanding via REFERENCES edges…")
        all_articles: list[dict] = []
        seen: set[tuple[str, str]] = set()

        for doc in docs:
            celex = doc.metadata.get("celex")
            article_number = doc.metadata.get("article_number")
            if not article_number:
                m = re.search(r"^article_number:\s*(.+)$", doc.page_content, re.MULTILINE)
                article_number = m.group(1).strip() if m else None
            if not article_number or not celex:
                continue
            if (article_number, celex) in seen:
                continue
            for art in self._expand_article(article_number, celex):
                key = (art["article_number"], art["celex"])
                if key not in seen:
                    seen.add(key)
                    all_articles.append(art)

        keyword_articles: list[dict] = []
        for stub in keyword_stubs:
            key = (stub["article_number"], stub["celex"])
            if key not in seen:
                for art in self._expand_article(stub["article_number"], stub["celex"]):
                    akey = (art["article_number"], art["celex"])
                    if akey not in seen:
                        seen.add(akey)
                        keyword_articles.append(art)
        all_articles = keyword_articles + all_articles

        if not all_articles:
            return {
                "answer": (
                    "No relevant articles were found in the knowledge graph. "
                    "Please ensure the ingestion pipeline has been run."
                ),
                "sources": [],
                "model": f"{LLM_PROVIDER}/{LLM_MODEL}",
                "version_date": "unknown",
                "strategy": "external_api",
            }

        # Stage 3 — External LLM synthesis
        llm_articles = all_articles[:LLM_CONTEXT_MAX_ARTICLES]
        context_text = format_context(llm_articles)

        logger.info("Stage 3: External LLM synthesis (%s/%s, %d articles)…",
                    LLM_PROVIDER, LLM_MODEL, len(llm_articles))
        chain = _LEGAL_CHAT_PROMPT | self._llm | StrOutputParser()
        start = time.monotonic()
        answer = chain.invoke({"context": context_text, "question": task_description})
        logger.info("External LLM completed in %.1fs.", time.monotonic() - start)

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

        return {
            "answer": answer,
            "sources": sources,
            "model": f"{LLM_PROVIDER}/{LLM_MODEL}",
            "version_date": all_articles[0].get("version_date", "unknown"),
            "strategy": "external_api",
        }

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
        """Check local Ollama (still used for embeddings)."""
        import requests as _requests
        try:
            resp = _requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
            return resp.status_code == 200
        except Exception as exc:
            logger.error("Ollama health check failed: %s", exc)
            return False

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def close(self) -> None:
        if self._driver:
            self._driver.close()
            logger.info("ExternalAPIEngine: Neo4j driver closed.")
