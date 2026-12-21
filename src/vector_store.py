"""Upload and statelessly delta-sync Markdown articles in a Gemini File Search Store."""

from __future__ import annotations

import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from google import genai
from google.genai import errors

from src.chunker import count_tokens, estimate_chunks
from src.cleaner import CleanedArticle, compute_content_hash
from src.config import Settings

logger = logging.getLogger(__name__)
DEFAULT_TIMEOUT_SECONDS = 600
POLL_INTERVAL_SECONDS = 2
MAX_RETRIES = 3


@dataclass(frozen=True)
class RemoteDoc:
    name: str
    display_name: str
    article_id: str | None
    content_hash: str | None


@dataclass(frozen=True)
class DeltaPlan:
    to_add: list[CleanedArticle]
    to_update: list[tuple[CleanedArticle, list[RemoteDoc]]]
    skipped: list[CleanedArticle]
    duplicate_docs: list[RemoteDoc]


@dataclass(frozen=True)
class SyncResult:
    store_name: str
    added: int
    updated: int
    skipped: int
    deduped: int
    embedded_files: int
    estimated_chunks: int
    total_in_store: int


def create_client(settings: Settings) -> genai.Client:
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


def _metadata(article_id: str, content_hash: str) -> list[dict[str, str]]:
    return [
        {"key": "article_id", "string_value": article_id},
        {"key": "content_hash", "string_value": content_hash},
    ]


def _extract_article_id_from_text(path: Path, content: str) -> str:
    match = re.search(r"(?m)^Article ID:\s*(.+?)\s*$", content)
    return match.group(1) if match else path.stem


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, errors.APIError):
        return exc.code == 429 or exc.code >= 500
    return isinstance(exc, (httpx.RequestError, ConnectionError))


def _call_with_retry(action_name: str, fn: Any, max_retries: int = MAX_RETRIES) -> Any:
    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            return fn()
        except Exception as exc:
            if not _is_retryable(exc) or attempt >= max_retries:
                raise
            last_error = exc
            delay = 2.0 * attempt
            logger.warning(
                "%s failed (%s). Retrying in %.1fs (%d/%d)...",
                action_name,
                exc,
                delay,
                attempt,
                max_retries,
            )
            time.sleep(delay)
    raise RuntimeError(f"{action_name} failed: {last_error}")


def _wait_for_operation(client: genai.Client, operation: Any, timeout: int) -> Any:
    """Poll until indexing finishes; retry only the poll request, never re-upload."""
    deadline = time.monotonic() + timeout
    while not operation.done:
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Gemini File Search upload exceeded {timeout}s")
        time.sleep(POLL_INTERVAL_SECONDS)
        operation = _call_with_retry(
            "Polling upload operation",
            lambda op=operation: client.operations.get(op),
        )
    error = getattr(operation, "error", None)
    if error:
        raise RuntimeError(f"Gemini File Search upload failed: {error}")
    return operation


def upload_article(
    client: genai.Client,
    store_name: str,
    path: Path,
    settings: Settings,
    *,
    content: str | None = None,
    article_id: str | None = None,
    content_hash: str | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    max_retries: int = MAX_RETRIES,
) -> Any:
    """Upload and index one Markdown file, keeping upload and poll retries separate."""
    if content is None:
        content = path.read_text(encoding="utf-8")
    resolved_id = article_id or _extract_article_id_from_text(path, content)
    resolved_hash = content_hash or compute_content_hash(content)

    config = {
        "display_name": path.name,
        "mime_type": "text/markdown",
        "custom_metadata": _metadata(resolved_id, resolved_hash),
        "chunking_config": {
            "white_space_config": {
                "max_tokens_per_chunk": settings.max_tokens_per_chunk,
                "max_overlap_tokens": settings.max_overlap_tokens,
            }
        },
    }

    # Retry only upload initiation; once an operation is returned, poll it safely.
    operation = _call_with_retry(
        f"Upload {path.name}",
        lambda: client.file_search_stores.upload_to_file_search_store(
            file_search_store_name=store_name,
            file=str(path),
            config=config,
        ),
        max_retries=max_retries,
    )
    return _wait_for_operation(client, operation, timeout)


def list_documents(client: genai.Client, store_name: str) -> list[Any]:
    """List all documents indexed in a File Search Store."""
    # Pager auto-fetches subsequent pages on iteration.
    return list(client.file_search_stores.documents.list(parent=store_name))


def delete_document(client: genai.Client, doc_name: str) -> None:
    """Force-delete a document and its chunks from the File Search Store."""
    _call_with_retry(
        f"Delete {doc_name}",
        lambda: client.file_search_stores.documents.delete(
            name=doc_name, config={"force": True}
        ),
    )


def extract_doc_metadata(doc: Any) -> RemoteDoc:
    """Read article_id and content_hash from a Gemini Document (or dict equivalent)."""
    name = doc.get("name", "") if isinstance(doc, dict) else getattr(doc, "name", "")
    display_name = (
        doc.get("display_name", "")
        if isinstance(doc, dict)
        else getattr(doc, "display_name", "")
    )
    raw_meta = (
        doc.get("custom_metadata")
        if isinstance(doc, dict)
        else getattr(doc, "custom_metadata", None)
    ) or []

    meta: dict[str, str] = {}
    for entry in raw_meta:
        key = entry.get("key") if isinstance(entry, dict) else getattr(entry, "key", None)
        val = (
            entry.get("string_value")
            if isinstance(entry, dict)
            else getattr(entry, "string_value", None)
        )
        if key and val is not None:
            meta[str(key)] = str(val)

    return RemoteDoc(
        name=str(name or ""),
        display_name=str(display_name or ""),
        article_id=meta.get("article_id"),
        content_hash=meta.get("content_hash"),
    )


def classify_delta(
    articles: list[CleanedArticle],
    remote_documents: list[Any],
) -> DeltaPlan:
    """Compare local articles against remote store metadata to compute the sync delta."""
    by_article_id: dict[str, list[RemoteDoc]] = defaultdict(list)
    for raw_doc in remote_documents:
        remote = raw_doc if isinstance(raw_doc, RemoteDoc) else extract_doc_metadata(raw_doc)
        if remote.article_id:
            by_article_id[remote.article_id].append(remote)

    to_add: list[CleanedArticle] = []
    to_update: list[tuple[CleanedArticle, list[RemoteDoc]]] = []
    skipped: list[CleanedArticle] = []
    duplicate_docs: list[RemoteDoc] = []

    for article in articles:
        existing = by_article_id.get(article.article_id)
        if not existing:
            to_add.append(article)
            continue

        matching = [d for d in existing if d.content_hash == article.content_hash]
        if matching:
            skipped.append(article)
            kept = matching[0]
            duplicate_docs.extend(d for d in existing if d.name != kept.name)
        else:
            to_update.append((article, existing))

    return DeltaPlan(
        to_add=to_add,
        to_update=to_update,
        skipped=skipped,
        duplicate_docs=duplicate_docs,
    )


def sync_articles(
    client: genai.Client,
    store_name: str,
    articles: list[CleanedArticle],
    settings: Settings,
) -> SyncResult:
    """Statelessly delta-sync cleaned articles into the Gemini File Search Store."""
    remote_docs = list_documents(client, store_name)
    plan = classify_delta(articles, remote_docs)

    logger.info(
        "Delta plan -> add: %d, update: %d, skip: %d, dedupe: %d (remote docs: %d)",
        len(plan.to_add),
        len(plan.to_update),
        len(plan.skipped),
        len(plan.duplicate_docs),
        len(remote_docs),
    )

    added = 0
    updated = 0
    deduped = 0
    deleted_old = 0
    estimated_chunks = 0

    try:
        for dup in plan.duplicate_docs:
            delete_document(client, dup.name)
            deduped += 1
            logger.info("Removed duplicate %s (%s)", dup.display_name, dup.name)

        for article, old_docs in plan.to_update:
            if article.file_path is None:
                raise ValueError(f"Article {article.article_id} has no file_path to upload")
            for old_doc in old_docs:
                delete_document(client, old_doc.name)
                deleted_old += 1
                logger.info("Deleted outdated %s (%s)", old_doc.display_name, old_doc.name)
            upload_article(
                client,
                store_name,
                article.file_path,
                settings,
                content=article.markdown,
                article_id=article.article_id,
                content_hash=article.content_hash,
            )
            updated += 1
            estimated_chunks += estimate_chunks(
                count_tokens(article.markdown),
                settings.max_tokens_per_chunk,
                settings.max_overlap_tokens,
            )
            logger.info("Updated %s", article.file_path.name)

        for article in plan.to_add:
            if article.file_path is None:
                raise ValueError(f"Article {article.article_id} has no file_path to upload")
            upload_article(
                client,
                store_name,
                article.file_path,
                settings,
                content=article.markdown,
                article_id=article.article_id,
                content_hash=article.content_hash,
            )
            added += 1
            estimated_chunks += estimate_chunks(
                count_tokens(article.markdown),
                settings.max_tokens_per_chunk,
                settings.max_overlap_tokens,
            )
            logger.info("Added %s", article.file_path.name)
    except Exception:
        logger.error(
            "Sync stopped after added=%d, updated=%d, deduped=%d. Store: %s",
            added,
            updated,
            deduped,
            store_name,
        )
        raise

    total_in_store = len(remote_docs) - deduped - deleted_old + updated + added
    return SyncResult(
        store_name=store_name,
        added=added,
        updated=updated,
        skipped=len(plan.skipped),
        deduped=deduped,
        embedded_files=added + updated,
        estimated_chunks=estimated_chunks,
        total_in_store=total_in_store,
    )


def _load_local_articles(output_dir: Path) -> list[CleanedArticle]:
    articles: list[CleanedArticle] = []
    for path in sorted(output_dir.glob("*.md")):
        content = path.read_text(encoding="utf-8")
        title_match = re.search(r"(?m)^#\s+(.+?)\s*$", content)
        url_match = re.search(r"(?m)^Article URL:\s*(.+?)\s*$", content)
        updated_match = re.search(r"(?m)^Last Updated:\s*(.+?)\s*$", content)
        articles.append(
            CleanedArticle(
                article_id=_extract_article_id_from_text(path, content),
                title=title_match.group(1) if title_match else path.stem,
                slug=path.stem,
                html_url=url_match.group(1) if url_match else "",
                updated_at=updated_match.group(1) if updated_match else "",
                markdown=content,
                content_hash=compute_content_hash(content),
                file_path=path,
            )
        )
    return articles


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    settings = Settings.from_env()
    articles = _load_local_articles(settings.output_dir)
    if not articles:
        raise RuntimeError(
            f"No Markdown articles found in {settings.output_dir}; run src.scraper first"
        )

    client = create_client(settings)
    store_name = get_or_create_store(client, settings)
    result = sync_articles(client, store_name, articles, settings)
    print(
        f"Delta summary -> added: {result.added}, updated: {result.updated}, "
        f"skipped: {result.skipped} | embedded: {result.embedded_files} files "
        f"(~{result.estimated_chunks} chunks, estimated) | total in store: {result.total_in_store}"
    )


if __name__ == "__main__":
    main()
