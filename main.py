"""Single-run pipeline: scrape -> clean Markdown -> delta sync -> summary log."""

from __future__ import annotations

import logging
import sys
import time
from datetime import datetime, timezone

from src.config import Settings
from src.log_publisher import publish_run_log
from src.scraper import scrape_and_save
from src.vector_store import create_client, get_or_create_store, sync_articles

logger = logging.getLogger(__name__)


def format_summary(
    timestamp: str,
    elapsed_seconds: float,
    scraped_count: int,
    added: int,
    updated: int,
    skipped: int,
    deduped: int,
    embedded_files: int,
    estimated_chunks: int,
    total_in_store: int,
    store_name: str,
) -> str:
    lines = [
        f"[{timestamp}] Sync completed in {elapsed_seconds:.1f}s",
        f"Store: {store_name}",
        f"Articles scraped: {scraped_count}",
        f"Delta summary -> added: {added}, updated: {updated}, skipped: {skipped}"
        + (f", deduped: {deduped}" if deduped else ""),
        f"Embedded this run -> files: {embedded_files}, chunks: ~{estimated_chunks} (estimated)",
        f"Total in vector store -> files: {total_in_store}",
    ]
    return "\n".join(lines)


def run() -> int:
    start = time.monotonic()
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    settings = Settings.from_env()

    articles = scrape_and_save(settings)
    client = create_client(settings)
    store_name = get_or_create_store(client, settings)
    result = sync_articles(client, store_name, articles, settings)

    elapsed = time.monotonic() - start
    summary = format_summary(
        timestamp=timestamp,
        elapsed_seconds=elapsed,
        scraped_count=len(articles),
        added=result.added,
        updated=result.updated,
        skipped=result.skipped,
        deduped=result.deduped,
        embedded_files=result.embedded_files,
        estimated_chunks=result.estimated_chunks,
        total_in_store=result.total_in_store,
        store_name=result.store_name,
    )
    print("\n" + summary)

    publish_run_log(summary, settings.github_gist_id, settings.github_token)
    return 0


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    try:
        sys.exit(run())
    except Exception:
        logger.exception("Sync job failed.")
        sys.exit(1)


if __name__ == "__main__":
    main()
