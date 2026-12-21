"""Upload Markdown articles to a Gemini File Search Store."""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import Any

import httpx
from google import genai
from google.genai import errors

from src.chunker import count_tokens, estimate_chunks
from src.cleaner import compute_content_hash
from src.config import Settings

logger = logging.getLogger(__name__)
DEFAULT_TIMEOUT_SECONDS = 600
POLL_INTERVAL_SECONDS = 2
MAX_UPLOAD_RETRIES = 3


def _client(settings: Settings) -> genai.Client:
    return genai.Client(api_key=settings.api_key)


def get_or_create_store(client: genai.Client, settings: Settings) -> str:
    """Return the configured store or create one and print its resource name."""
    if settings.store_name:
        return settings.store_name
    store = client.file_search_stores.create(
        config={"display_name": settings.store_display_name}
    )
    name = getattr(store, "name", None)
    if not name:
        raise RuntimeError("Gemini created a File Search Store without a resource name")
    print(f"Created File Search Store: {name}")
    print("Set FILE_SEARCH_STORE_NAME in .env before a later run to reuse this store.")
    return name


def _metadata(path: Path, content: str) -> list[dict[str, str]]:
    article_id_match = re.search(r"(?m)^Article ID:\s*(.+?)\s*$", content)
    article_id = article_id_match.group(1) if article_id_match else path.stem
    return [
        {"key": "article_id", "string_value": article_id},
        {"key": "content_hash", "string_value": compute_content_hash(content)},
    ]


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, errors.APIError):
        return exc.code == 429 or exc.code >= 500
    return isinstance(exc, (httpx.RequestError, ConnectionError))


def _wait_for_operation(client: genai.Client, operation: Any, timeout: int) -> Any:
    deadline = time.monotonic() + timeout
    while not operation.done:
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Gemini File Search upload exceeded {timeout}s")
        time.sleep(POLL_INTERVAL_SECONDS)
        operation = client.operations.get(operation)
    error = getattr(operation, "error", None)
    if error:
        raise RuntimeError(f"Gemini File Search upload failed: {error}")
    return operation


def upload_article(
    client: genai.Client,
    store_name: str,
    path: Path,
    settings: Settings,
    content: str | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    max_retries: int = MAX_UPLOAD_RETRIES,
) -> Any:
    """Upload and wait for one Markdown file to be indexed."""
    if content is None:
        content = path.read_text(encoding="utf-8")
    config = {
        "display_name": path.name,
        "mime_type": "text/markdown",
        "custom_metadata": _metadata(path, content),
        "chunking_config": {
            "white_space_config": {
                "max_tokens_per_chunk": settings.max_tokens_per_chunk,
                "max_overlap_tokens": settings.max_overlap_tokens,
            }
        },
    }

    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            operation = client.file_search_stores.upload_to_file_search_store(
                file_search_store_name=store_name,
                file=str(path),
                config=config,
            )
            return _wait_for_operation(client, operation, timeout)
        except Exception as exc:
            if not _is_retryable(exc) or attempt >= max_retries:
                raise
            last_error = exc
            delay = 2.0 * attempt
            logger.warning(
                "Upload failed for %s (%s). Retrying in %.1fs (%d/%d)...",
                path.name,
                exc,
                delay,
                attempt,
                max_retries,
            )
            time.sleep(delay)
    raise RuntimeError(f"Failed to upload {path.name}: {last_error}")


def list_documents(client: genai.Client, store_name: str) -> list[Any]:
    """List all documents indexed in a File Search Store."""
    # Pager auto-fetches subsequent pages on iteration.
    return list(client.file_search_stores.documents.list(parent=store_name))


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    settings = Settings.from_env()
    paths = sorted(settings.output_dir.glob("*.md"))
    if not paths:
        raise RuntimeError(
            f"No Markdown articles found in {settings.output_dir}; run src.scraper first"
        )

    client = _client(settings)
    store_name = get_or_create_store(client, settings)
    uploaded_count = 0
    total_chunks = 0
    try:
        for path in paths:
            content = path.read_text(encoding="utf-8")
            upload_article(client, store_name, path, settings, content=content)
            uploaded_count += 1
            tokens = count_tokens(content)
            total_chunks += estimate_chunks(
                tokens, settings.max_tokens_per_chunk, settings.max_overlap_tokens
            )
            logger.info("Uploaded %s", path.name)
    except Exception:
        logger.error(
            "Stopped after %d/%d file(s). Store resource name: %s",
            uploaded_count,
            len(paths),
            store_name,
        )
        raise

    print(
        f"Embedded {uploaded_count} files (~{total_chunks} chunks, estimated) into {store_name}"
    )


if __name__ == "__main__":
    main()
