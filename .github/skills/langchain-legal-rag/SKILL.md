---
name: langchain-legal-rag
description: >
  Skill for building LangChain retrieval chains with Ollama local models for
  legal text analysis. Use when configuring RAG pipelines, writing legal prompts,
  or integrating Neo4j with LangChain for the EU AI Act.
---

# LangChain Legal RAG Skill

## Ollama Configuration
```python
from langchain_community.llms import Ollama
from langchain_community.embeddings import OllamaEmbeddings

llm = Ollama(
    model="gemma:2b",
    base_url="http://localhost:11434",
    temperature=0.1,  # low temp for legal precision
)

embeddings = OllamaEmbeddings(
    model="nomic-embed-text",
    base_url="http://localhost:11434",
)
```

## Neo4j Graph Connection
```python
from langchain_community.graphs import Neo4jGraph

graph = Neo4jGraph(
    url="bolt://localhost:7687",
    username="neo4j",
    password="ethicflow2024",
)
```

## Legal Prompt Template
```python
from langchain_core.prompts import ChatPromptTemplate

LEGAL_ANALYSIS_PROMPT = ChatPromptTemplate.from_template("""
You are a legal compliance assistant specializing in the EU AI Act (Regulation 2024/1689).

INSTRUCTIONS:
- Answer the question using ONLY the legal text provided below.
- Cite specific Article numbers and paragraph numbers in your answer.
- If the provided text does not contain enough information to answer, state:
  "The provided articles do not address this question."
- Use formal legal language appropriate for compliance analysis.
- Do NOT add information from outside the provided context.

LEGAL CONTEXT:
{context}

QUESTION: {question}

ANALYSIS:
""")
```

## Retrieval Strategy: Two-Stage Graph-Augmented RAG

### Stage 1: Vector Similarity
Find the most relevant article(s) using embedding similarity on article text.

### Stage 2: Graph Expansion
For each retrieved article, traverse `REFERENCES` edges to pull in related articles.

```python
GRAPH_RETRIEVAL_QUERY = """
MATCH (a:Article)
WHERE a.article_number = $article_number
OPTIONAL MATCH (a)-[:REFERENCES]->(ref:Article)
WITH a, collect(ref) as refs
RETURN a.text as primary_text,
       a.article_number as primary_article,
       a.celex as celex,
       a.official_url as url,
       [r IN refs | {
         text: r.text,
         article_number: r.article_number,
         celex: r.celex,
         official_url: r.official_url
       }] as referenced_articles
"""
```

## Chain Composition
```python
from langchain_core.runnables import RunnablePassthrough
from langchain_core.output_parsers import StrOutputParser

chain = (
    {"context": retriever, "question": RunnablePassthrough()}
    | LEGAL_ANALYSIS_PROMPT
    | llm
    | StrOutputParser()
)
```

## Error Handling
- Retry Ollama calls up to 3 times with exponential backoff
- If Neo4j is unreachable, raise a clear service unavailable error
- If no relevant articles are found, return empty context with a message

## Rules
- NEVER use OpenAI, Anthropic, or any external LLM API
- Temperature must stay low (0.0-0.2) for legal accuracy
- Always return source metadata (celex, article_number, official_url) alongside answers
