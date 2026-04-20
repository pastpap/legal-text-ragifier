"""
api/dependencies.py

FastAPI dependency injection for the GraphRAG engine.

The engine is a module-level singleton (initialised once at startup via the
FastAPI lifespan handler). `get_rag_engine()` is used as a FastAPI Depends
to inject the ready engine into endpoint handlers.
"""

import logging
from typing import Annotated

from fastapi import Depends, HTTPException, status

from core.engine_factory import get_engine

logger = logging.getLogger(__name__)


def get_rag_engine():
    """
    Return the initialised analysis engine singleton.
    Raises HTTP 503 if the engine has not been initialised yet
    (e.g. startup failed).
    """
    engine = get_engine()
    if not engine._initialized:
        logger.error("RAG engine requested before initialisation completed.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Analysis service is not ready. Please retry shortly.",
        )
    return engine


# Convenience type alias for endpoint signatures
RAGEngineDep = Annotated[object, Depends(get_rag_engine)]
