"""
scripts/run_ingestion.py

Full ingestion pipeline runner:
  1. Check SPARQL for latest consolidated CELEX
  2. Download XML + metadata from EUR-Lex
  3. Parse and load into Neo4j knowledge graph

Usage (from project root):
  python -m scripts.run_ingestion
  python -m scripts.run_ingestion --force   # re-download even if cached
"""

import argparse
import logging
import sys
from pathlib import Path

# Ensure project root is on path when run directly
sys.path.insert(0, str(Path(__file__).parent.parent))

from ingestion.update_checker import fetch_latest_consolidated_version
from ingestion.eurlex_client import fetch_document, extract_version_date
from ingestion.graph_builder import build_graph

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def main(force: bool = False) -> None:
    logger.info("═══ EthicFlow Ingestion Pipeline ═══")

    # Step 1 — SPARQL update check
    logger.info("Step 1/3: Checking for latest consolidated version…")
    version = fetch_latest_consolidated_version()
    if not version:
        logger.error("Could not retrieve version information. Aborting.")
        sys.exit(1)
    logger.info("Using CELEX: %s  |  Date: %s", version.celex, version.date)
    logger.info("Official URL: %s", version.official_url)

    # Step 2 — EUR-Lex download
    logger.info("Step 2/3: Fetching legal text and metadata from EUR-Lex…")
    if force:
        # Remove cached files so they are re-downloaded
        data_dir = Path(__file__).parent.parent / "data"
        for pattern in (
            f"{version.celex}_raw.xhtml",
            f"{version.celex}_raw.xml",
            f"{version.celex}_meta.json",
        ):
            p = data_dir / pattern
            if p.exists():
                p.unlink()
                logger.info("Removed cached file: %s", p)

    xml_path, metadata = fetch_document(version.celex)
    if not xml_path:
        logger.error("XML download failed. Aborting.")
        sys.exit(1)

    version_date = extract_version_date(metadata or {}, version.celex)
    logger.info("Version date resolved to: %s", version_date)

    # Step 3 — Graph build
    logger.info("Step 3/3: Building Neo4j knowledge graph…")
    build_graph(
        xml_path=xml_path,
        celex=version.celex,
        version_date=version_date,
    )

    logger.info("═══ Ingestion complete ═══")
    logger.info("CELEX     : %s", version.celex)
    logger.info("Version   : %s", version_date)
    logger.info("Source    : %s", version.official_url)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="EthicFlow EU AI Act ingestion pipeline")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download XML/metadata even if cached on disk",
    )
    args = parser.parse_args()
    main(force=args.force)
