"""
ingestion/eurlex_client.py

Fetches EU AI Act content from EUR-Lex using HTTP content negotiation:
  - XHTML legal text via Accept: application/xhtml+xml (OJ ENG expression)
  - XML metadata notice via Accept: application/xml;notice=object
  - JSON-LD metadata (title, date, URL) via Accept: application/ld+json

Content-negotiation strategy:
  1. Try fetching the XHTML legal text of the base OJ publication (CELEX `3XXXXXX`).
     The consolidated version (`02024R1689-20240712`) often lacks an English expression
     in Cellar; the base OJ publication always has one.
  2. Metadata (title, date) is fetched from the object notice of the consolidated CELEX.

All downloaded artifacts are saved to data/ with naming:
  {celex}_raw.xhtml  — full legal text (XHTML from the OJ expression)
  {celex}_meta.json  — JSON-LD metadata
"""

import json
import logging
import re
import time
from pathlib import Path
from typing import Optional

import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).parent.parent / "data"
CELLAR_BASE_URL = "http://publications.europa.eu/resource/celex"

HEADERS_XHTML = {
    "Accept": "application/xhtml+xml",
    "User-Agent": "EthicFlow-LegalRAG/1.0",
}
HEADERS_META = {
    "Accept": "application/xml;notice=object",
    "User-Agent": "EthicFlow-LegalRAG/1.0",
}
HEADERS_JSONLD = {
    "Accept": "application/ld+json",
    "User-Agent": "EthicFlow-LegalRAG/1.0",
}


def _resource_url(celex: str) -> str:
    return f"{CELLAR_BASE_URL}/{celex}"


def _base_act_celex(celex: str) -> str:
    """
    Derive the base OJ publication CELEX from a consolidated CELEX.

    Consolidated CELEXs start with '0' and include a date suffix:
      e.g. '02024R1689-20240712' → '32024R1689'

    The base act CELEX starts with '3' (Regulation in Official Journal).
    If the CELEX is already a base act (starts with '3'), it is returned as-is.
    """
    if celex.startswith("0"):
        core = celex[1:]  # '2024R1689-20240712'
        core = re.sub(r"-\d{8}$", "", core)  # '2024R1689'
        return f"3{core}"  # '32024R1689'
    return celex


def _oj_eng_expression_url(base_celex: str) -> Optional[str]:
    """
    Derive the OJ English expression URI for a base act CELEX.

    EUR-Lex serves XHTML legal text via the Official Journal expression URI.
    For Regulations (type 'R'), the OJ L-series ID is constructed as:
      L_{YEAR}{NUMBER:05d}   e.g. 32024R1689 → L_202401689

    This endpoint accepts 'Accept: application/xhtml+xml' and serves the full
    legal text — unlike the CELEX URL which returns 400 for this Accept header.
    """
    OJ_BASE = "http://publications.europa.eu/resource/oj"
    # Match CELEX pattern: 3{YEAR}{TYPE}{NUMBER}  e.g. 32024R1689
    m = re.match(r"^3(\d{4})([A-Z])(\d+)$", base_celex)
    if not m:
        return None
    year, doc_type, number = m.group(1), m.group(2), m.group(3)
    series = "L" if doc_type in ("R", "L", "D") else None
    if not series:
        return None
    oj_id = f"{series}_{year}{int(number):05d}"  # L_202401689
    return f"{OJ_BASE}/{oj_id}.ENG"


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
    Fetch the full legal XHTML text for the given CELEX.

    Strategy:
      1. Derive the base OJ act CELEX from a consolidated CELEX.
      2. Construct the OJ English expression URI (e.g. L_202401689.ENG).
      3. Fetch via Accept: application/xhtml+xml — EUR-Lex redirects to DOC_1.

    The consolidated CELEX URL returns 400 for XHTML requests; the OJ expression
    URI is the correct entry point for the English legal text.

    Saves to data/{celex}_raw.xhtml and returns the path, or None on failure.
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out_path = DATA_DIR / f"{celex}_raw.xhtml"

    if out_path.exists():
        logger.info("XHTML already cached at %s — skipping download.", out_path)
        return out_path

    base = _base_act_celex(celex)
    oj_url = _oj_eng_expression_url(base)
    if not oj_url:
        logger.error("Cannot derive OJ expression URL for CELEX %s.", celex)
        return None

    logger.info("Fetching XHTML for CELEX %s via OJ expression %s…", celex, oj_url)
    response = _fetch_with_retry(oj_url, HEADERS_XHTML)
    if response is None or "html" not in response.headers.get("Content-Type", ""):
        logger.error("Failed to fetch legal XHTML for CELEX %s.", celex)
        return None

    out_path.write_bytes(response.content)
    logger.info("XHTML saved to %s (%d bytes).", out_path, len(response.content))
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
