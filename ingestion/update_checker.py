"""
ingestion/update_checker.py

SPARQL client that queries the EU Publications Office endpoint to detect
the latest consolidated version (CELEX prefix '0') of the EU AI Act.

Base CELEX: 32024R1689 (Regulation 2024/1689 — the EU AI Act)
Consolidated pattern: 02024R1689-YYYYMMDD
"""

import logging
import time
from dataclasses import dataclass
from typing import Optional

import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

SPARQL_ENDPOINT = "http://publications.europa.eu/webapi/rdf/sparql"
BASE_CELEX = "32024R1689"
CONSOLIDATED_PREFIX = "02024R1689"

SPARQL_QUERY = """
PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>

SELECT DISTINCT ?celex ?date ?title
WHERE {
  ?work cdm:resource_legal_id_celex ?celex .
  OPTIONAL { ?work cdm:work_date_document ?date . }
  OPTIONAL {
    ?expr cdm:expression_belongs_to_work ?work .
    ?expr cdm:expression_uses_language
          <http://publications.europa.eu/resource/authority/language/ENG> .
    ?expr cdm:expression_title ?title .
  }
  FILTER(STRSTARTS(STR(?celex), "02024R1689"))
}
ORDER BY DESC(?date)
LIMIT 10
"""


@dataclass
class ConsolidatedVersion:
    celex: str
    date: str
    title: Optional[str]
    official_url: str


def _build_official_url(celex: str) -> str:
    return f"https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:{celex}"


def fetch_latest_consolidated_version(
    retries: int = 3,
    retry_delay: float = 2.0,
) -> Optional[ConsolidatedVersion]:
    """
    Query the EU Cellar SPARQL endpoint for the latest consolidated version
    of the EU AI Act.

    Returns the newest ConsolidatedVersion, or None if no consolidated
    version exists yet (falls back to the base act).
    """
    headers = {
        "Accept": "application/sparql-results+json",
        "User-Agent": "EthicFlow-LegalRAG/1.0",
    }
    params = {"query": SPARQL_QUERY, "format": "application/sparql-results+json"}

    for attempt in range(1, retries + 1):
        try:
            logger.info("Querying SPARQL endpoint (attempt %d/%d)…", attempt, retries)
            response = requests.get(
                SPARQL_ENDPOINT,
                headers=headers,
                params=params,
                timeout=30,
            )
            response.raise_for_status()
            data = response.json()
            bindings = data.get("results", {}).get("bindings", [])

            if not bindings:
                logger.warning(
                    "No consolidated versions found for %s. "
                    "Falling back to base act CELEX: %s",
                    CONSOLIDATED_PREFIX,
                    BASE_CELEX,
                )
                return _base_act_fallback()

            # First result is newest (ORDER BY DESC)
            best = bindings[0]
            celex = best["celex"]["value"]
            date = best.get("date", {}).get("value", "unknown")
            title = best.get("title", {}).get("value")

            version = ConsolidatedVersion(
                celex=celex,
                date=date,
                title=title,
                official_url=_build_official_url(celex),
            )
            logger.info(
                "Latest consolidated version found: %s (date: %s)",
                celex,
                date,
            )
            return version

        except requests.exceptions.RequestException as exc:
            logger.error("SPARQL request failed (attempt %d): %s", attempt, exc)
            if attempt < retries:
                time.sleep(retry_delay)
            else:
                logger.error("All SPARQL retries exhausted. Falling back to base act.")
                return _base_act_fallback()

    return None


def _base_act_fallback() -> ConsolidatedVersion:
    """Return the original (non-consolidated) act as a fallback."""
    return ConsolidatedVersion(
        celex=BASE_CELEX,
        date="2024-07-12",
        title="Regulation (EU) 2024/1689 — Artificial Intelligence Act",
        official_url=_build_official_url(BASE_CELEX),
    )


if __name__ == "__main__":
    version = fetch_latest_consolidated_version()
    if version:
        print(f"\nCELEX      : {version.celex}")
        print(f"Date       : {version.date}")
        print(f"Title      : {version.title}")
        print(f"Official URL: {version.official_url}")
