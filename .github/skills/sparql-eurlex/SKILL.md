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

### ⚠️ Critical: Consolidated CELEXes Have No English in Cellar
The consolidated CELEX `02024R1689-20240712` has expressions for many EU languages
but **NOT English**. The English legal text is only reachable via the base act OJ publication.
The SPARQL endpoint finds the consolidated CELEX, but its English content is inaccessible via CELEX URI.

### ✅ Correct Approach: OJ ENG Expression URI
```python
# Step 1: Derive the OJ ENG expression URI from a consolidated CELEX
def _oj_eng_expression_url(consolidated_celex: str) -> str:
    # e.g. "02024R1689-20240712" → "http://publications.europa.eu/resource/oj/L_202401689.ENG"
    base = consolidated_celex.lstrip("0").split("-")[0]  # "2024R1689"
    year = int(base[:4])                                 # 2024
    number = int(base[5:])                               # 1689
    oj_id = f"L_{year}{number:05d}"                      # "L_202401689"
    return f"http://publications.europa.eu/resource/oj/{oj_id}.ENG"

# Step 2: Fetch with Accept: application/xhtml+xml
import requests
url = _oj_eng_expression_url("02024R1689-20240712")
response = requests.get(url, headers={"Accept": "application/xhtml+xml"}, allow_redirects=True)
# Redirects through Cellar CDN to full XHTML (~1.26MB for EU AI Act)
# Save as {celex}_raw.xhtml
```

### ❌ Wrong Approaches (do NOT use)
| What you might try | What you actually get | Why it fails |
|---|---|---|
| `Accept: application/xml;notice=object` | CDM metadata XML (`<NOTICE type="object">` root) | Returns metadata not legal text |
| `Accept: application/xhtml+xml` on `resource/celex/{consolidated_celex}` | HTTP 400 | No English expression for consolidated CELEX |
| EUR-Lex website directly | AWS WAF 202 JavaScript challenge | Bot protection blocks direct fetch |
| `Accept: application/ld+json` on consolidated CELEX | HTTP 400 | Same — no English expression |

### XHTML Article Structure (EUR-Lex OJ Format)
After fetching via OJ ENG expression URI, articles are structured as:
```html
<div id="art_1">
  <div class="eli-title">
    <p class="oj-ti-art">Article 1</p>
    <p class="oj-sti-art">Subject matter</p>
  </div>
  <!-- article body paragraphs -->
</div>

<!-- Skip sub-elements: id="art_1.tit_1" — filter with "." in art_id -->
```

Parse with BeautifulSoup:
```python
from bs4 import BeautifulSoup

soup = BeautifulSoup(xhtml_content, "lxml")
for div in soup.find_all("div", id=True):
    art_id = div.get("id", "")
    if not art_id.startswith("art_") or "." in art_id:
        continue
    num_tag = div.find("p", class_="oj-ti-art")
    title_tag = div.find("p", class_="oj-sti-art")
    article_number = num_tag.get_text(strip=True)  # "Article 1"
    title = title_tag.get_text(strip=True) if title_tag else ""
    text = div.get_text(separator=" ", strip=True)
```

### Official EUR-Lex URL (for traceability)
```
https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:{CELEX}
```

## Common Pitfalls
- The SPARQL endpoint has rate limits — add 1s delay between requests
- Consolidated versions have CELEX prefix `0`, original acts have `3`
- Always filter for English language: `<http://publications.europa.eu/resource/authority/language/ENG>`
- **`Accept: application/xml;notice=object` fetches metadata XML, NOT legal text** — this is the most common mistake
- SPARQL correctly finds the consolidated CELEX but that CELEX's English content is only in the base OJ publication
- The JSON-LD metadata fetch (`Accept: application/ld+json`) always returns 400 for consolidated CELEXes — skip it; parse the version date from the CELEX suffix instead (e.g. `02024R1689-20240712` → `2024-07-12`)
