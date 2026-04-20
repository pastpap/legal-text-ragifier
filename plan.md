# Project Blueprint: EU AI Act Local GraphRAG API (EthicFlow)

## Project Overview
A 100% local, offline microservice for EthicFlow. It fetches the EU AI Act via the official EU Cellar API, tracks updates via SPARQL, stores the law as a Knowledge Graph in Neo4j, and uses a local Gemma model to provide compliance analysis with full legal traceability.

## Tech Stack
* **Language:** Python 3.11+
* **Graph DB:** Neo4j (Local)
* **LLM:** Ollama (Gemma:2b, Nomic-Embed-Text)
* **Framework:** FastAPI, LangChain
* **Deployment:** Docker Compose

---

## Execution Phases

### Phase 1: Project Setup & Dependencies
* **Goal:** Initialize folders and environment.
* **Tasks:** Create `data/`, `ingestion/`, `api/`, `core/`. Generate `requirements.txt` with: `fastapi`, `uvicorn`, `neo4j`, `langchain`, `langchain-community`, `beautifulsoup4`, `requests`, `rdflib`.

### Phase 2: Autonomous Data Ingestion (The "Self-Healing" Pipeline)
* **Task 2.1: `ingestion/update_checker.py`:** Build a SPARQL client to query `http://publications.europa.eu/webapi/rdf/sparql`. It must check if a "Consolidated Version" (CELEX starting with '0') exists for the AI Act (Base CELEX `32024R1689`).
* **Task 2.2: `ingestion/eurlex_client.py`:** Use the newest CELEX from the checker. Fetch XML using HTTP Header `Accept: application/xml`. Fetch metadata (Title, URL, Version) using `Accept: application/ld+json`.
* **Task 2.3: `ingestion/graph_builder.py`:** Parse XML into Article nodes in Neo4j. 
* **Metadata Rule:** Every node MUST have: `celex`, `article_number`, `official_url`, and `version_date`.
* **Edge Rule:** Detect strings like "Article X" and create `REFERENCES` edges between nodes.

### Phase 3: The GraphRAG Engine
* **Task 3.1:** Initialize LangChain's `Neo4jGraph` and `Ollama` (model: `gemma:2b`).
* **Task 3.2:** Build a retrieval chain that finds a relevant article AND its neighbors (referenced articles) to provide full context.
* **Task 3.3:** Prompt Engineering: Instruct Gemma to answer ONLY using the retrieved text and to cite specific Article/Paragraph numbers.

### Phase 4: API Layer (EthicFlow Integration)
* **Task 4.1:** Create FastAPI schemas. The response must include a `sources` array containing the CELEX and official EUR-Lex URLs for every article used in the answer.
* **Task 4.2:** Endpoint `POST /analyze` to process EthicFlow task descriptions.

### Phase 5: Containerization
* **Task 5.1:** `Dockerfile` for the Python API.
* **Task 5.2:** `docker-compose.yml` orchestrating `neo4j`, `ollama` (with auto-pull for Gemma), and the `api` service.
