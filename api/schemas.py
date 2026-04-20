"""
api/schemas.py

Pydantic request/response models for the EthicFlow EU AI Act compliance API.

The `sources` array in AnalyzeResponse is the legal traceability contract:
every article that contributed to the answer must appear here with its
CELEX identifier and official EUR-Lex URL.
"""

from typing import Optional
from pydantic import BaseModel, Field, field_validator


class AnalyzeRequest(BaseModel):
    """Incoming compliance analysis request from EthicFlow."""

    task_description: str = Field(
        ...,
        min_length=10,
        max_length=4000,
        description=(
            "Description of the AI system or use-case to analyse for "
            "EU AI Act compliance."
        ),
        examples=[
            "We use a machine learning model to score job applicants by "
            "analysing their facial expressions during video interviews."
        ],
    )
    context: Optional[str] = Field(
        None,
        max_length=2000,
        description=(
            "Optional additional context about the AI system, such as "
            "the sector, user base, or deployment environment."
        ),
    )


class Source(BaseModel):
    """
    A single legal citation — one article from the EU AI Act that was
    used when generating the compliance analysis.
    """

    celex: str = Field(
        ...,
        description="CELEX identifier of the consolidated version used.",
        examples=["02024R1689-20240801"],
    )
    article_number: str = Field(
        ...,
        description="Article number as it appears in the regulation.",
        examples=["Article 6"],
    )
    title: Optional[str] = Field(
        None,
        description="Article heading, if available.",
        examples=["Classification Rules for High-Risk AI Systems"],
    )
    official_url: str = Field(
        ...,
        description="Direct EUR-Lex URL to the article's consolidated version.",
        examples=[
            "https://eur-lex.europa.eu/legal-content/EN/TXT/"
            "?uri=CELEX:02024R1689-20240801"
        ],
    )

    @field_validator("official_url")
    @classmethod
    def url_must_be_eurlex(cls, v: str) -> str:
        if not v.startswith("https://eur-lex.europa.eu"):
            raise ValueError("official_url must point to eur-lex.europa.eu")
        return v


class AnalyzeResponse(BaseModel):
    """
    Structured compliance analysis response.

    The `sources` list guarantees traceability: every claim in `answer`
    is grounded in one of the listed articles, identified by CELEX and
    direct EUR-Lex URL.
    """

    answer: str = Field(
        ...,
        description="LLM-generated compliance analysis citing specific articles.",
    )
    sources: list[Source] = Field(
        ...,
        description=(
            "All EU AI Act articles retrieved and used to generate the answer. "
            "Each entry carries a CELEX identifier and an official EUR-Lex URL."
        ),
    )
    model: str = Field(
        default="gemma3:4b",
        description="Model used for synthesis (e.g. 'gemma3:4b' or 'openai/gpt-4o-mini').",
    )
    version_date: str = Field(
        ...,
        description=(
            "Date of the consolidated EU AI Act version that was analysed "
            "(ISO 8601 format, e.g. 2024-08-01)."
        ),
    )
    strategy: str = Field(
        default="local_llm",
        description=(
            "Retrieval strategy used: 'local_llm' | 'keyword' | 'external_api'. "
            "Set via RETRIEVAL_STRATEGY environment variable."
        ),
    )


class HealthResponse(BaseModel):
    """Service health status."""

    status: str = Field(..., examples=["healthy", "degraded"])
    neo4j: str = Field(..., examples=["connected", "disconnected"])
    ollama: str = Field(..., examples=["connected", "disconnected"])
    graph_loaded: bool = Field(
        ...,
        description="True if Article nodes exist in the Neo4j graph.",
    )
