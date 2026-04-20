# EthicFlow — EU AI Act GraphRAG API

## Project Identity
This is **EthicFlow's Legal GraphRAG API** — a 100% local, offline microservice that fetches the EU AI Act from the official EU Cellar API, stores it as a Knowledge Graph in Neo4j, and uses a local Gemma model via Ollama to provide compliance analysis with full legal traceability.

## Hard Constraints
- **100% Local**: No external AI APIs. All LLM inference runs through Ollama (gemma3:4b, nomic-embed-text).
- **Traceability**: Every response must include the original CELEX identifier and the official EUR-Lex URL. No hallucinated citations.
- **File-First**: Always specify the target file path when generating code.

## Agent Roster
- **`orchestrator`** — Entry point for all tasks. Routes work to specialized sub-agents, sequences multi-domain changes, enforces constraints, and runs the Documentation Check.
- **`data-engineer`** — owns `ingestion/` and `data/`
- **`rag-engineer`** — owns `core/`
- **`backend-engineer`** — owns `api/`
- **`devops-engineer`** — owns `Dockerfile`, `docker-compose.yml`, `scripts/`

## Tech Stack
- Python 3.11+
- Neo4j (local, bolt://localhost:7687)
- Ollama (http://localhost:11434)
- FastAPI + Uvicorn
- LangChain + LangChain Community
- Docker Compose for orchestration

## Project Structure
```
legal-text-ragifier/
├── api/              # FastAPI endpoints and Pydantic schemas
├── core/             # GraphRAG engine (LangChain + Neo4j + Ollama)
├── ingestion/        # Data pipeline (SPARQL checker, EUR-Lex client, graph builder)
├── data/             # Downloaded XML/JSON from EUR-Lex (gitignored)
├── .github/
│   ├── agents/       # Custom Copilot agent profiles
│   └── skills/       # Specialized Copilot skills
├── Dockerfile
├── docker-compose.yml
└── requirements.txt
```

## Key Legal References
- **Base CELEX**: `32024R1689` (EU AI Act, Regulation 2024/1689)
- **Consolidated prefix**: `0` (e.g., `02024R1689-20240801`)
- **EUR-Lex URL pattern**: `https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:{celex}`
- **SPARQL endpoint**: `http://publications.europa.eu/webapi/rdf/sparql`

## Code Style
- Use type hints on all function signatures.
- Use `logging` module, never `print()` for operational output.
- Pydantic models for all API request/response schemas.
- Async FastAPI endpoints where I/O is involved.

## Documentation Check (After Every Change)
After completing any code change, always ask:

1. **README.md** — Does this change affect how to run, configure, or use the project?
2. **Skill files** (`.github/skills/*/SKILL.md`) — Was a new pattern, pitfall, or API behaviour discovered?  
   Update the relevant skill so agents don't repeat the same mistakes.
3. **Agent files** (`.github/agents/*.agent.md`) — Does the agent's scope, tools, or responsibilities need updating?
4. **`copilot-instructions.md`** — Does the tech stack, structure, or any hard constraint change?

If the answer is **yes** to any of the above, update the relevant file as part of the same commit.
