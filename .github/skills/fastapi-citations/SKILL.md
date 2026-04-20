---
name: fastapi-citations
description: >
  Skill for building FastAPI endpoints with structured legal citation responses.
  Use when designing API schemas, creating endpoints, or ensuring the sources
  array contract is met for EthicFlow integration.
---

# FastAPI Legal Citations Skill

## Application Setup
```python
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(
    title="EthicFlow EU AI Act API",
    description="GraphRAG-powered compliance analysis for the EU AI Act",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
```

## Pydantic Schema Contract

### Request
```python
from pydantic import BaseModel, Field

class AnalyzeRequest(BaseModel):
    task_description: str = Field(
        ...,
        description="Description of the AI system or task to analyze for compliance",
        min_length=10,
    )
    context: str | None = Field(
        None,
        description="Optional additional context about the AI system",
    )
```

### Response — The Traceability Contract
```python
class Source(BaseModel):
    celex: str = Field(..., description="CELEX identifier, e.g. 02024R1689-20240801")
    article_number: str = Field(..., description="Article number, e.g. Article 6")
    title: str | None = Field(None, description="Article title if available")
    official_url: str = Field(..., description="Full EUR-Lex URL")

class AnalyzeResponse(BaseModel):
    answer: str = Field(..., description="LLM-generated compliance analysis")
    sources: list[Source] = Field(
        ...,
        description="Every article used in generating the answer",
        min_length=1,
    )
    model: str = Field(default="gemma:2b", description="Model used for analysis")
    version_date: str = Field(..., description="Date of the consolidated version used")
```

## Endpoint Pattern
```python
from fastapi import HTTPException

@app.post("/analyze", response_model=AnalyzeResponse)
async def analyze(request: AnalyzeRequest):
    try:
        result = await rag_engine.analyze(request.task_description, request.context)
        return AnalyzeResponse(
            answer=result["answer"],
            sources=[Source(**s) for s in result["sources"]],
            model=result.get("model", "gemma:2b"),
            version_date=result["version_date"],
        )
    except ConnectionError:
        raise HTTPException(status_code=503, detail="AI service unavailable")
```

## Health Check
```python
@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "neo4j": check_neo4j(),
        "ollama": check_ollama(),
    }
```

## Rules
- The `sources` array MUST contain at least one source for every response
- `official_url` must be a valid EUR-Lex link: `https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:{celex}`
- Use async for all I/O-bound endpoints
- Return 503 for downstream service failures (Neo4j, Ollama)
- Use dependency injection for service connections
