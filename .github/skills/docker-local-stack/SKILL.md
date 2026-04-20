---
name: docker-local-stack
description: >
  Skill for containerizing the EthicFlow stack with Docker Compose. Use when
  building Dockerfiles, writing docker-compose.yml, configuring Ollama auto-pull,
  or setting up Neo4j in containers.
---

# Docker Local Stack Skill

## docker-compose.yml Structure

```yaml
version: "3.9"

services:
  neo4j:
    image: neo4j:5-community
    ports:
      - "7474:7474"
      - "7687:7687"
    environment:
      NEO4J_AUTH: neo4j/ethicflow2024
      NEO4J_PLUGINS: '[]'
    volumes:
      - neo4j_data:/data
    healthcheck:
      test: ["CMD", "cypher-shell", "-u", "neo4j", "-p", "ethicflow2024", "RETURN 1"]
      interval: 10s
      timeout: 5s
      retries: 5

  ollama:
    image: ollama/ollama:latest
    ports:
      - "11434:11434"
    volumes:
      - ollama_data:/root/.ollama
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:11434/api/tags"]
      interval: 10s
      timeout: 5s
      retries: 5

  ollama-pull:
    image: ollama/ollama:latest
    depends_on:
      ollama:
        condition: service_healthy
    entrypoint: ["/bin/sh", "-c"]
    command:
      - |
        ollama pull gemma:2b
        ollama pull nomic-embed-text
    environment:
      OLLAMA_HOST: http://ollama:11434

  api:
    build: .
    ports:
      - "8000:8000"
    environment:
      NEO4J_URI: bolt://neo4j:7687
      NEO4J_USERNAME: neo4j
      NEO4J_PASSWORD: ethicflow2024
      OLLAMA_BASE_URL: http://ollama:11434
    depends_on:
      neo4j:
        condition: service_healthy
      ollama-pull:
        condition: service_completed_successfully

volumes:
  neo4j_data:
  ollama_data:
```

## Dockerfile Pattern
```dockerfile
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

## .dockerignore
```
.git
.github
__pycache__
*.pyc
.env
data/
.venv
```

## Ollama Model Auto-Pull Pattern
The `ollama-pull` service:
1. Waits for Ollama to be healthy
2. Pulls `gemma:2b` and `nomic-embed-text`
3. Exits with success
4. The `api` service depends on it completing successfully

This ensures models are available before the API starts accepting requests.

## Environment Variables (.env.example)
```env
NEO4J_URI=bolt://localhost:7687
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=ethicflow2024
OLLAMA_BASE_URL=http://localhost:11434
```

## Commands
```bash
# Start everything
docker compose up -d

# Watch logs
docker compose logs -f api

# Rebuild after code changes
docker compose up -d --build api

# Reset graph database
docker compose down -v neo4j_data
```

## Rules
- All inter-service communication uses Docker DNS (service names)
- Models persist in `ollama_data` volume — only pulled once
- Neo4j data persists in `neo4j_data` volume
- Never expose services externally in production without auth
