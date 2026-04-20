---
name: neo4j-graph-modeling
description: >
  Skill for designing and querying the Neo4j knowledge graph for EU legislation.
  Use when creating Cypher queries, defining node schemas, building graph
  traversals, or debugging Neo4j connections.
---

# Neo4j Graph Modeling Skill — EU Legislation

## Connection
```python
from neo4j import GraphDatabase

driver = GraphDatabase.driver(
    "bolt://localhost:7687",
    auth=("neo4j", "ethicflow2024")
)
```

## Graph Schema

### Node Labels & Required Properties

#### Article
```cypher
CREATE (a:Article {
  celex: "02024R1689-20240801",
  article_number: "Article 6",
  title: "Classification Rules for High-Risk AI Systems",
  text: "...",
  official_url: "https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:02024R1689-20240801",
  version_date: "2024-08-01"
})
```

#### Chapter, Section, Recital, Annex
Same required properties: `celex`, `official_url`, `version_date` plus label-specific fields.

### Edge Types

#### REFERENCES (article-to-article cross-reference)
```cypher
MATCH (a:Article {article_number: "Article 6"}),
      (b:Article {article_number: "Article 52"})
CREATE (a)-[:REFERENCES {context: "referred to in Article 52"}]->(b)
```

#### PART_OF (structural hierarchy)
```cypher
MATCH (a:Article {article_number: "Article 6"}),
      (c:Chapter {number: "III"})
CREATE (a)-[:PART_OF]->(c)
```

## Key Cypher Patterns

### Find article by number
```cypher
MATCH (a:Article)
WHERE a.article_number = $article_number
RETURN a
```

### Find article + all referenced articles (1-hop)
```cypher
MATCH (a:Article)
WHERE a.article_number = $article_number
OPTIONAL MATCH (a)-[:REFERENCES]->(ref:Article)
RETURN a, collect(ref) as referenced_articles
```

### Full-text search on article text
```cypher
MATCH (a:Article)
WHERE a.text CONTAINS $search_term
RETURN a.article_number, a.text, a.celex, a.official_url
ORDER BY a.article_number
```

### Get all articles with their references (graph overview)
```cypher
MATCH (a:Article)-[r:REFERENCES]->(b:Article)
RETURN a.article_number, type(r), b.article_number
```

## Constraints & Indexes
```cypher
CREATE CONSTRAINT article_celex_number IF NOT EXISTS
FOR (a:Article) REQUIRE (a.celex, a.article_number) IS UNIQUE;

CREATE INDEX article_text IF NOT EXISTS
FOR (a:Article) ON (a.text);
```

## Python Driver Pattern
```python
def run_query(driver, query: str, params: dict = None) -> list:
    with driver.session() as session:
        result = session.run(query, params or {})
        return [record.data() for record in result]
```

## Rules
- Always use parameterized queries (`$variable`) — never string interpolation
- Every node must have `celex` and `official_url`
- Close sessions and drivers properly
- Use `MERGE` instead of `CREATE` to avoid duplicates during re-ingestion
- **Truncate long text fields** before upsert — nomic-embed-text has an ~8192 token context limit.
  Neo4j stores full text but the embedding is computed from a truncated version (`MAX_EMBED_TEXT_CHARS = 3000`).

## ⚠️ Neo4j 5.x Config Keys
Neo4j 5.x removed several legacy configuration keys. Using them causes container crash at startup:
```
Unrecognized setting. No declared setting with name: server.memory.pagecache_size.
```
**Fix**: Remove deprecated keys from `docker-compose.yml` environment.
Use the underscore-double-underscore format for Neo4j 5.x:
```yaml
# Old (broken in 5.x):
NEO4J_server_memory_pagecache_size: "512m"

# New (5.x format):
NEO4J_server_memory_pagecache__size: "512m"
# Or just omit it and let Neo4j auto-tune
```
If unsure, set `NEO4J_server_config_strict__validation_enabled: "false"` to soft-fail on unknown keys.
