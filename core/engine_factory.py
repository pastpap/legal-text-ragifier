"""
core/engine_factory.py

Strategy factory for EU AI Act compliance analysis engines.

Reads RETRIEVAL_STRATEGY env var at startup and returns the appropriate engine.
All engines share the same public interface:
  analyze(task_description, context) -> dict
  check_neo4j() -> bool
  check_ollama() -> bool
  close() -> None

Strategies
──────────
  local_llm    (default) — GraphRAGEngine
                           Ollama + Neo4jVector + REFERENCES graph expansion.
                           Best quality. Slow on CPU (~30–90s per query).

  keyword      — KeywordEngine
                 BM25 full-text index + LEGAL_TERM_MAP keyword lookup. No LLM.
                 Fastest (<100ms). Returns relevant articles + excerpts.

  external_api — ExternalAPIEngine
                 Same retrieval as local_llm + an external API for synthesis
                 (OpenAI, Anthropic, Mistral, Groq, …). 1–4s per query.
                 Requires LLM_PROVIDER, LLM_API_KEY, LLM_MODEL env vars.
"""

import logging
import os
from typing import Optional, Protocol, runtime_checkable

from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

RETRIEVAL_STRATEGY = os.getenv("RETRIEVAL_STRATEGY", "local_llm")


@runtime_checkable
class AnalysisEngine(Protocol):
    """Structural interface shared by all engine strategies."""

    _initialized: bool

    def analyze(
        self,
        task_description: str,
        context: Optional[str] = None,
    ) -> dict: ...

    def check_neo4j(self) -> bool: ...

    def check_ollama(self) -> bool: ...

    def close(self) -> None: ...


# ── Singleton ──────────────────────────────────────────────────────────────────

_engine: Optional[AnalysisEngine] = None


def create_engine() -> AnalysisEngine:
    """Instantiate the engine for the configured RETRIEVAL_STRATEGY."""
    strategy = RETRIEVAL_STRATEGY.strip().lower()
    logger.info("Creating analysis engine — strategy: '%s'", strategy)

    if strategy == "keyword":
        from core.keyword_engine import KeywordEngine
        return KeywordEngine()  # type: ignore[return-value]

    if strategy == "external_api":
        from core.external_engine import ExternalAPIEngine
        return ExternalAPIEngine()  # type: ignore[return-value]

    if strategy != "local_llm":
        logger.warning(
            "Unknown RETRIEVAL_STRATEGY '%s' — falling back to 'local_llm'.", strategy
        )

    from core.rag_engine import GraphRAGEngine
    return GraphRAGEngine()  # type: ignore[return-value]


def get_engine() -> AnalysisEngine:
    """Return the module-level engine singleton, initialising it on first call."""
    global _engine
    if _engine is None:
        _engine = create_engine()
        _engine.initialize()
    return _engine
