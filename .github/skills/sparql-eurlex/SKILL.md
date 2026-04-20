---
name: sparql-eurlex
description: >
  Skill for querying the EU Publications Office SPARQL endpoint and navigating
  the EUR-Lex content negotiation API. Use when building or debugging SPARQL
  queries, fetching CELEX documents, or working with the CDM ontology.
---

# SPARQL & EUR-Lex API Skill

## SPARQL Endpoint
- URL: `http://publications.europa.eu/webapi/rdf/sparql`
- Method: GET with `query` parameter (URL-encoded) and `Accept: application/sparql-results+json`

## CDM Ontology Prefixes
```sparql
PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
PREFIX dc: <http://purl.org/dc/elements/1.1/>
PREFIX owl: <http://www.w3.org/2002/07/owl#>
```

## Key SPARQL Patterns

### Find consolidated versions of a base act
```sparql
PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
SELECT DISTINCT ?celex ?date ?title WHERE {
  ?work cdm:resource_legal_id_celex ?celex .
  ?work cdm:work_date_document ?date .
  OPTIONAL { ?work cdm:work_has_resource-type ?type }
  ?expr cdm:expression_belongs_to_work ?work .
  ?expr cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/ENG> .
  OPTIONAL { ?expr cdm:expression_title ?title }
  FILTER(STRSTARTS(STR(?celex), "02024R1689"))
}
ORDER BY DESC(?date)
LIMIT 10
```

### Check for updates since a date
```sparql
FILTER(?date > "2024-01-01"^^xsd:date)
```

## Content Negotiation for EUR-Lex

### Base URI pattern
```
http://publications.europa.eu/resource/celex/{CELEX}
```

### Fetch formats
| Format | Accept Header |
|--------|--------------|
| XML (Formex/AkomaNtoso) | `application/xml;notice=object` |
| Metadata (JSON-LD) | `application/ld+json` |
| HTML | `text/html` |
| RDF/XML | `application/rdf+xml` |

### Example fetch
```python
import requests

celex = "02024R1689-20240801"
base_url = f"http://publications.europa.eu/resource/celex/{celex}"

# Fetch XML
xml_response = requests.get(base_url, headers={"Accept": "application/xml;notice=object"})

# Fetch metadata
meta_response = requests.get(base_url, headers={"Accept": "application/ld+json"})
```

### Official EUR-Lex URL (for traceability)
```
https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:{CELEX}
```

## Common Pitfalls
- The SPARQL endpoint has rate limits — add 1s delay between requests
- Consolidated versions have CELEX prefix `0`, original acts have `3`
- Always filter for English language: `<http://publications.europa.eu/resource/authority/language/ENG>`
- XML structure varies between Formex and Akoma Ntoso — handle both
