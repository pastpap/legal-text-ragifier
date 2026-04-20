"""
ingestion/eurlex_client.py

Fetches EU AI Act content from EUR-Lex using HTTP content negotiation:
  - XML (Formex/Akoma Ntoso) via Accept: application/xml;notice=object
  - JSON-LD metadata (title, date, URL)  via Accept: application/ld+json

All downloaded artifacts are saved to data/ with naming:
  {celex}_raw.xml   — full legal text
  {celex}_meta.json — JSON-LD metadata
"""

import json
import logging
import time
from pathlib import Path
from typing import Optional

import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).parent.parent / "data"
CELLAR_BASE_URL = "http://publications.europa.eu/resource/celex"

HEADERS_XML = {
    "Accept": "application/xml;notice=object",
    "User-Agent": "EthicFlow-LegalRAG/1.0",
}
HEADERS_JSONLD = {
    "Accept": "application/ld+json",
    "User-Agent": "EthicFlow-LegalRAG/1.0",
}


def _resource_url(celex: str) -> str:
    return f"{CELLAR_BASE_URL}/{celex}"


def _fetch_with_retry(
    url: str,
    headers: dict,
    retries: int = 3,
    retry_delay: float = 2.0,
) -> Optional[requests.Response]:
    """GET a URL with retry logic. Returns the response or None on failure."""
    for attempt in range(1, retries + 1):
        try:
            logger.info("GET %s (attempt %d/%d)", url, attempt, retries)
            response = requests.get(url, headers=headers, timeout=60, allow_redirects=True)
            response.raise_for_status()
            return response
        except requests.exceptions.RequestException as exc:
            logger.error("Request failed (attempt %d): %s", attempt, exc)
            if attempt < retries:
                time.sleep(retry_delay)
    return None


def fetch_xml(celex: str) -> Optional[Path]:
    """
    Fetch the full legal XML text for the given CELEX.
    Saves to data/{celex}_raw.xml and returns the path, or None on failure.
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out_path = DATA_DIR / f"{celex}_raw.xml"

    if out_path.exists():
        logger.info("XML already cached at %s — skipping download.", out_path)
        return out_path

    response = _fetch_with_retry(_resource_url(celex), HEADERS_XML)
    if response is None:
        logger.error("Failed to fetch XML for CELEX %s.", celex)
        return None

    content_type = response.headers.get("Content-Type", "")
    if "xml" not in content_type:
        logger.warning(
            "Unexpected Content-Type '%s' for XML request. Saving anyway.", content_type
        )

    out_path.write_bytes(response.content)
    logger.info("XML saved to %s (%d bytes).", out_path, len(response.content))
    return out_path


def fetch_metadata(celex: str) -> Optional[dict]:
    """
    Fetch JSON-LD metadata for the given CELEX (title, date, URL).
    Saves to data/{celex}_meta.json and returns the parsed dict, or None on failure.
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out_path = DATA_DIR / f"{celex}_meta.json"

    if out_path.exists():
        logger.info("Metadata already cached at %s — loading from disk.", out_path)
        return json.loads(out_path.read_text(encoding="utf-8"))

    response = _fetch_with_retry(_resource_url(celex), HEADERS_JSONLD)
    if response is None:
        logger.error("Failed to fetch metadata for CELEX %s.", celex)
        return None

    try:
        meta = response.json()
    except json.JSONDecodeError as exc:
        logger.error("Failed to parse JSON-LD response: %s", exc)
        return None

    out_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info("Metadata saved to %s.", out_path)
    return meta


def extract_version_date(metadata: dict, celex: str) -> str:
    """
    Extract version date from JSON-LD metadata.
    Falls back to parsing the CELEX suffix (e.g. 02024R1689-20240801 → 2024-08-01).
    """
    # JSON-LD may expose the date under various keys depending on CDM version
    for key in ("http://publications.europa.eu/ontology/cdm#work_date_document",
                "schema:dateCreated", "dateCreated", "date"):
        if key in metadata:
            value = metadata[key]
            if isinstance(value, list):
                value = value[0]
            if isinstance(value, dict):
                value = value.get("@value", "")
            return str(value)[:10]

    # Fallback: parse from CELEX suffix e.g. "02024R1689-20240801"
    if "-" in celex:
        suffix = celex.split("-")[-1]  # "20240801"
        if len(suffix) == 8 and suffix.isdigit():
            return f"{suffix[:4]}-{suffix[4:6]}-{suffix[6:]}"

    return "unknown"


def fetch_document(celex: str) -> tuple[Optional[Path], Optional[dict]]:
    """
    Convenience wrapper: fetch both XML and metadata for a CELEX.
    Returns (xml_path, metadata_dict).
    """
    logger.info("Fetching full document for CELEX: %s", celex)
    xml_path = fetch_xml(celex)
    # Rate-limit courtesy pause between requests
    time.sleep(1.0)
    metadata = fetch_metadata(celex)
    return xml_path, metadata


if __name__ == "__main__":
    import sys
    from ingestion.update_checker import fetch_latest_consolidated_version

    version = fetch_latest_consolidated_version()
    if not version:
        print("Could not determine CELEX. Exiting.")
        sys.exit(1)

    print(f"Fetching CELEX: {version.celex}")
    xml_path, meta = fetch_document(version.celex)

    if xml_path:
        print(f"XML saved   : {xml_path}")
    if meta:
        date = extract_version_date(meta, version.celex)
        print(f"Version date: {date}")
        print(f"Official URL: {version.official_url}")
