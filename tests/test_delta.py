"""Unit tests for stateless delta classification and separated upload/poll retries."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from google.genai import errors

from src.cleaner import CleanedArticle
from src.config import Settings
from src.vector_store import classify_delta, extract_doc_metadata, upload_article


def _article(article_id: str, content_hash: str) -> CleanedArticle:
    return CleanedArticle(
        article_id=article_id,
        title=f"Title {article_id}",
        slug=f"article-{article_id}",
        html_url=f"https://support.example.com/articles/{article_id}",
        updated_at="2026-12-01T00:00:00Z",
        markdown=f"body-{content_hash}",
        content_hash=content_hash,
        file_path=Path(f"article-{article_id}.md"),
    )


def _remote_doc(name: str, article_id: str, content_hash: str) -> dict:
    return {
        "name": name,
        "display_name": f"article-{article_id}.md",
        "custom_metadata": [
            {"key": "article_id", "string_value": article_id},
            {"key": "content_hash", "string_value": content_hash},
        ],
    }


def test_extract_doc_metadata_supports_sdk_objects() -> None:
    sdk_doc = SimpleNamespace(
        name="fileSearchStores/s1/documents/d1",
        display_name="guide.md",
        custom_metadata=[
            SimpleNamespace(key="article_id", string_value="42"),
            SimpleNamespace(key="content_hash", string_value="abc123def456"),
        ],
    )
    remote = extract_doc_metadata(sdk_doc)

    assert remote.name == "fileSearchStores/s1/documents/d1"
    assert remote.display_name == "guide.md"
    assert remote.article_id == "42"
    assert remote.content_hash == "abc123def456"


def test_classify_delta_identifies_add_update_skip_and_duplicates() -> None:
    local_articles = [
        _article("1", "hash_same"),
        _article("2", "hash_new"),
        _article("3", "hash_added"),
    ]
    remote_docs = [
        _remote_doc("doc-1a", "1", "hash_same"),
        _remote_doc("doc-1b", "1", "hash_same"),  # duplicate
        _remote_doc("doc-2-old", "2", "hash_old"),
    ]

    plan = classify_delta(local_articles, remote_docs)

    assert [a.article_id for a in plan.skipped] == ["1"]
    assert [d.name for d in plan.duplicate_docs] == ["doc-1b"]
    assert [(a.article_id, [d.name for d in old]) for a, old in plan.to_update] == [
        ("2", ["doc-2-old"])
    ]
    assert [a.article_id for a in plan.to_add] == ["3"]


def test_upload_article_retries_poll_without_reuploading() -> None:
    settings = Settings(
        api_key="test-key",
        store_name="fileSearchStores/s1",
        store_display_name="test-store",
        zendesk_base_url="https://support.example.com",
        zendesk_locale="en-us",
        max_articles=50,
        output_dir=Path("data/articles"),
        max_tokens_per_chunk=500,
        max_overlap_tokens=100,
        github_gist_id="",
        github_token="",
    )
    client = MagicMock()
    pending_op = MagicMock(done=False, error=None)
    done_op = MagicMock(done=True, error=None)
    transient_err = errors.APIError(
        503, {"error": {"message": "temporary outage", "status": "UNAVAILABLE"}}
    )

    client.file_search_stores.upload_to_file_search_store.return_value = pending_op
    client.operations.get.side_effect = [transient_err, done_op]

    with patch("src.vector_store.time.sleep") as mock_sleep:
        result = upload_article(
            client,
            settings.store_name,
            Path("article-3.md"),
            settings,
            content="body-hash_added",
            article_id="3",
            content_hash="hash_added",
        )

    assert result is done_op
    assert client.file_search_stores.upload_to_file_search_store.call_count == 1
    assert client.operations.get.call_count == 2
    assert mock_sleep.call_count >= 1
    upload_cfg = client.file_search_stores.upload_to_file_search_store.call_args.kwargs[
        "config"
    ]
    assert upload_cfg["mime_type"] == "text/markdown"
    assert upload_cfg["chunking_config"]["white_space_config"] == {
        "max_tokens_per_chunk": 500,
        "max_overlap_tokens": 100,
    }
