"""
api/main.py

EthicFlow EU AI Act Compliance API.

Endpoints:
  GET  /health    — liveness + readiness check (Neo4j, Ollama, graph loaded)
  POST /analyze   — compliance analysis with full legal source traceability

The GraphRAG engine is initialised once at startup (FastAPI lifespan) and
shared across requests via dependency injection.
"""

import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware

from api.dependencies import RAGEngineDep
from api.schemas import AnalyzeRequest, AnalyzeResponse, HealthResponse, Source
from core.engine_factory import get_engine

logger = logging.getLogger(__name__)


# ── Lifespan ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Initialise the RAG engine at startup; close the Neo4j driver on shutdown."""
    logger.info("Starting EthicFlow API — initialising GraphRAG engine…")
    engine = get_engine()          # triggers initialize() on first call
    logger.info("GraphRAG engine ready.")
    yield
    logger.info("Shutting down EthicFlow API…")
    engine.close()


# ── Application ───────────────────────────────────────────────────────────────

app = FastAPI(
    title="EthicFlow — EU AI Act Compliance API",
    description=(
        "100% local GraphRAG service for EU AI Act compliance analysis. "
        "Every answer is grounded in official EUR-Lex legal text and includes "
        "full source traceability via CELEX identifiers and direct article URLs."
    ),
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Endpoints ─────────────────────────────────────────────────────────────────

@app.get(
    "/health",
    response_model=HealthResponse,
    summary="Service health check",
    tags=["Infrastructure"],
)
async def health(engine: RAGEngineDep) -> HealthResponse:
    """
    Check liveness and readiness of all downstream services.

    - **neo4j**: whether the graph database is reachable
    - **ollama**: whether the local LLM service is reachable
    - **graph_loaded**: whether Article nodes exist in the graph
      (False means the ingestion pipeline has not been run yet)
    """
    neo4j_ok = engine.check_neo4j()
    ollama_ok = engine.check_ollama()

    overall = "healthy" if (neo4j_ok and ollama_ok) else "degraded"

    return HealthResponse(
        status=overall,
        neo4j="connected" if neo4j_ok else "disconnected",
        ollama="connected" if ollama_ok else "disconnected",
        graph_loaded=neo4j_ok,
    )


@app.post(
    "/analyze",
    response_model=AnalyzeResponse,
    summary="Analyse an AI system for EU AI Act compliance",
    tags=["Compliance"],
    responses={
        200: {"description": "Compliance analysis with legal citations"},
        503: {"description": "Neo4j or Ollama service unavailable"},
    },
)
async def analyze(
    request: AnalyzeRequest,
    engine: RAGEngineDep,
) -> AnalyzeResponse:
    """
    Analyse an AI system or use-case description for compliance with the
    EU AI Act (Regulation 2024/1689).

    The response includes:
    - **answer**: legal compliance analysis citing specific Article numbers
    - **sources**: every EU AI Act article used, with CELEX ID and EUR-Lex URL
    - **model**: the local Ollama model that generated the answer
    - **version_date**: the consolidated Act version that was analysed
    """
    logger.info(
        "Received /analyze request (description length: %d chars)",
        len(request.task_description),
    )

    try:
        result = engine.analyze(
            task_description=request.task_description,
            context=request.context,
        )
    except ConnectionError as exc:
        logger.error("Downstream connection error during analysis: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="A downstream service (Neo4j or Ollama) is unavailable. "
                   "Please retry shortly.",
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected error during analysis: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Analysis failed due to an internal error.",
        ) from exc

    sources = [
        Source(
            celex=s["celex"],
            article_number=s["article_number"],
            title=s.get("title"),
            official_url=s["official_url"],
        )
        for s in result.get("sources", [])
    ]

    logger.info(
        "Analysis complete — %d source(s) cited, model: %s",
        len(sources),
        result.get("model"),
    )

    return AnalyzeResponse(
        answer=result["answer"],
        sources=sources,
        model=result.get("model", "gemma3:4b"),
        version_date=result.get("version_date", "unknown"),
        strategy=result.get("strategy", "local_llm"),
    )
