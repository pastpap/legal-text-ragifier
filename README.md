# ⚖️ EthicFlow — EU AI Act GraphRAG API

> **A 100% local, privacy-first compliance intelligence engine.**  
> Ask plain-English questions about the EU AI Act. Get legally-traced answers, cited down to the exact Article and paragraph, sourced directly from the official EUR-Lex database — no cloud, no external AI API, no guesswork.

---

## 🧭 Why This Exists

The EU AI Act (Regulation 2024/1689) is dense, cross-referential legal text. A compliance team asking *"Is our emotion recognition system high-risk?"* shouldn't have to manually trace Article 6, then follow its reference to Annex III, then cross-check Article 50. That's what machines are for.

This service does exactly that — autonomously, offline, and with full transparency about which legal text was used to generate every answer. No hallucinated citations. No "as per my training data." Every claim is grounded in the **exact version** of the law that was fetched and ingested, stamped with a CELEX identifier and a direct EUR-Lex URL.

---

## 🏗️ How It Works

```
  EU Cellar SPARQL API
        │
        ▼
 ┌─────────────────┐
 │  update_checker  │  ← Detects newest consolidated version (CELEX)
 └────────┬────────┘
          │ newest CELEX e.g. 02024R1689-20240801
          ▼
 ┌─────────────────┐
 │  eurlex_client   │  ← Fetches XML + metadata via content negotiation
 └────────┬────────┘
          │ raw XML + JSON-LD metadata
          ▼
 ┌─────────────────┐
 │  graph_builder   │  ← Parses Articles, builds REFERENCES edges
 └────────┬────────┘
          │ Article nodes with celex, url, version_date
          ▼
      Neo4j Graph
          │
          ▼
 ┌─────────────────┐
 │   rag_engine     │  ← LangChain: vector search → graph expansion → Gemma
 └────────┬────────┘
          │ answer + traced sources
          ▼
 ┌─────────────────┐
 │   FastAPI /analyze│  ← Returns answer + sources[] with CELEX + EUR-Lex URL
 └─────────────────┘
```

### The Graph Advantage

Unlike a flat vector database, the knowledge graph captures **cross-references between articles**. When Article 6 references Article 52, that edge is stored explicitly. During retrieval, the engine expands to include referenced neighbors — giving the LLM the full legal context, not just the most similar text snippet.

---

## 🛠️ Tech Stack

| Layer | Technology | Purpose |
|---|---|---|
| **LLM** | [Ollama](https://ollama.ai) + `gemma3:4b` | 100% local text generation |
| **Embeddings** | Ollama + `nomic-embed-text` | Semantic article search |
| **Graph DB** | [Neo4j](https://neo4j.com) 5 Community | Knowledge graph storage |
| **RAG Framework** | [LangChain](https://langchain.com) | Retrieval chain orchestration |
| **API** | [FastAPI](https://fastapi.tiangolo.com) | REST interface for EthicFlow |
| **Data Source** | [EU Cellar API](https://publications.europa.eu/en/web/cellar) | Official EU legislation |
| **Deployment** | [Docker Compose](https://docs.docker.com/compose/) | Local microservice stack |
| **Language** | Python 3.11+ | All backend code |

---

## 📦 Prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker + Compose v2)
- ~8 GB free disk space (Neo4j data + Ollama models)
- ~4 GB RAM available for containers

> **No GPU required.** `gemma3:4b` runs on CPU. Inference is slower (~30–90s) but fully functional. Switch to `keyword` strategy for instant responses.

---

## 🚀 Running the Stack

### 1. Clone & configure

```bash
git clone https://github.com/pastpap/legal-text-ragifier.git
cd legal-text-ragifier

cp .env.example .env
# Edit .env if you want to change passwords or ports
```

### 2. Start everything

```bash
docker compose up -d
```

Docker Compose will:
1. Start **Neo4j** and wait until it's healthy
2. Start **Ollama** and pull `gemma3:4b` + `nomic-embed-text` *(first run: ~5 GB download)*
3. Start the **FastAPI app** once both services are ready

### 3. Ingest the EU AI Act

```bash
docker compose exec api python -m ingestion.update_checker
docker compose exec api python -m ingestion.graph_builder
```

This fetches the latest consolidated version of the AI Act from EUR-Lex, parses every Article, and loads the knowledge graph into Neo4j. Takes ~2 minutes.

### 4. Verify

```bash
curl http://localhost:8000/health
```

```json
{
  "status": "healthy",
  "neo4j": "connected",
  "ollama": "connected"
}
```

---

## 🔍 API Usage

### `POST /analyze`

Analyze an AI system or use-case for EU AI Act compliance.

**Request:**

```bash
curl -X POST http://localhost:8000/analyze \
  -H "Content-Type: application/json" \
  -d '{
    "task_description": "We use a machine learning model to assess job candidates by analyzing their facial expressions during video interviews.",
    "context": "The system is used by HR teams across EU member states."
  }'
```

**Response:**

```json
{
  "answer": "The described system constitutes a high-risk AI system under Article 6 of the EU AI Act, as it falls within the scope of Annex III, Point 4(a), which covers AI systems used in employment decisions affecting persons. Furthermore, if the system analyses facial expressions to infer emotional states, it may be subject to the prohibitions outlined in Article 5(1)(f) concerning the exploitation of biometric data to deduce sensitive characteristics. The provider must comply with transparency obligations under Article 52 and the conformity assessment requirements of Chapter V.",
  "sources": [
    {
      "celex": "02024R1689-20240801",
      "article_number": "Article 6",
      "title": "Classification Rules for High-Risk AI Systems",
      "official_url": "https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:02024R1689-20240801"
    },
    {
      "celex": "02024R1689-20240801",
      "article_number": "Article 5",
      "title": "Prohibited Artificial Intelligence Practices",
      "official_url": "https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:02024R1689-20240801"
    },
    {
      "celex": "02024R1689-20240801",
      "article_number": "Article 52",
      "title": "Transparency Obligations",
      "official_url": "https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:02024R1689-20240801"
    }
  ],
  "model": "gemma:2b",
  "version_date": "2024-08-01"
}
```

Every article in `sources` is a **live, clickable link** to the official EU legislation. The CELEX ID identifies the exact consolidated version that was analyzed.

### `GET /health`

Returns service status for Neo4j and Ollama.

---

## ⚡ Retrieval Strategies

Three interchangeable strategies are available via the `RETRIEVAL_STRATEGY` environment variable:

| Strategy | Speed | Quality | How |
|---|---|---|---|
| `local_llm` *(default)* | ~30–90s | ★★★★☆ | Ollama LLM synthesis over vector + graph retrieval |
| `keyword` | **<100ms** | ★★★☆☆ | BM25 full-text + legal term map, no LLM |
| `external_api` | ~1–4s | ★★★★★ | Same retrieval + OpenAI / Anthropic / compatible API |

**Switch strategies without rebuilding:**

```bash
# Instant keyword responses — great for prototyping
RETRIEVAL_STRATEGY=keyword docker compose up -d --force-recreate api

# External LLM (requires API key)
RETRIEVAL_STRATEGY=external_api \
LLM_PROVIDER=openai \
LLM_API_KEY=sk-... \
LLM_MODEL=gpt-4o-mini \
docker compose up -d --force-recreate api
```

Or set them permanently in `.env`:

```env
RETRIEVAL_STRATEGY=keyword          # local_llm | keyword | external_api
LLM_PROVIDER=openai                 # openai | openai_compatible | anthropic
LLM_API_KEY=sk-...
LLM_MODEL=gpt-4o-mini
LLM_API_BASE=                       # custom base URL (openai_compatible only)
```

> **Note:** `keyword` mode does not require Ollama for inference — only for embeddings (used during ingestion).  
> `external_api` mode uses local Ollama embeddings for retrieval but an external API for answer synthesis.

The `strategy` field in every response tells you which engine generated the answer:

```json
{ "strategy": "keyword", "model": "bm25+keyword", ... }
```

### Interactive API docs

```
http://localhost:8000/docs
```

---

## 📁 Project Structure

```
legal-text-ragifier/
├── api/
│   ├── main.py           # FastAPI app, endpoints
│   ├── schemas.py        # Pydantic request/response models
│   └── dependencies.py   # Dependency injection (Neo4j, RAG engine)
├── core/
│   ├── engine_factory.py  # Strategy factory (local_llm / keyword / external_api)
│   ├── rag_engine.py      # GraphRAG retrieval chain (LangChain + Neo4j + Ollama)
│   ├── keyword_engine.py  # BM25 + legal-term keyword engine (no LLM)
│   ├── external_engine.py # External API engine (OpenAI / Anthropic / compatible)
│   └── prompts.py         # Legal analysis prompt templates
├── ingestion/
│   ├── update_checker.py # SPARQL client — detects latest CELEX version
│   ├── eurlex_client.py  # EUR-Lex HTTP client with content negotiation
│   └── graph_builder.py  # XML parser + Neo4j graph writer
├── data/                 # Downloaded XML/JSON (gitignored)
├── .github/
│   ├── copilot-instructions.md
│   ├── agents/           # Custom Copilot agent profiles
│   └── skills/           # Specialized Copilot skills
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── .env.example
```

---

## 🔐 Legal Traceability

Every API response guarantees:

| Field | What it is |
|---|---|
| `sources[].celex` | The exact consolidated version of the EU AI Act used (e.g. `02024R1689-20240712`) |
| `sources[].official_url` | Direct link to the article on EUR-Lex |
| `sources[].article_number` | The specific article cited in the answer |
| `version_date` | The date of the consolidated version analyzed |
| `strategy` | Retrieval strategy used: `local_llm`, `keyword`, or `external_api` |

The ingestion pipeline polls the EU Cellar SPARQL endpoint for new consolidated versions. When a new version is detected, re-running the ingestion pipeline updates the graph — hence *"self-healing"*.

---

## 🧑‍💻 Development Setup (without Docker)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Start Neo4j and Ollama separately, then:
uvicorn api.main:app --reload --port 8000
```

Set environment variables from `.env.example` or export them directly:

```bash
export NEO4J_URI=bolt://localhost:7687
export NEO4J_USERNAME=neo4j
export NEO4J_PASSWORD=ethicflow2024
export OLLAMA_BASE_URL=http://localhost:11434
export RETRIEVAL_STRATEGY=local_llm   # or: keyword, external_api
```

---

## 🤖 Copilot Agents

This repository ships with five specialized Copilot CLI agents under `.github/agents/`:

| Agent | Invoke with | Owns |
|---|---|---|
| `orchestrator` | `/agent` → orchestrator | Coordinates all agents, delegates tasks |
| `data-engineer` | `/agent` → data-engineer | `ingestion/` pipeline |
| `rag-engineer` | `/agent` → rag-engineer | `core/` RAG + strategy engines |
| `backend-engineer` | `/agent` → backend-engineer | `api/` layer |
| `devops-engineer` | `/agent` → devops-engineer | `Dockerfile`, `docker-compose.yml` |

Skills for SPARQL queries, Neo4j Cypher, LangChain patterns, FastAPI schemas, and Docker Compose are in `.github/skills/`.

---

## 📜 License

This project is open source. The EU AI Act text is © European Union, available under the terms of EUR-Lex. Legal text is fetched from official sources only.
