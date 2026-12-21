"""Fetch Zendesk Help Center articles and save them as Markdown."""

from __future__ import annotations

import logging
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

from src.cleaner import CleanedArticle, clean_article
from src.config import Settings

logger = logging.getLogger(__name__)

YOUTUBE_SUPPLEMENT_LIMIT = 5

DEFAULT_HEADERS = {
    "User-Agent": "KB-Sync-Engine/1.0 (+https://github.com)",
    "Accept": "application/json",
}


def _get_json_with_retry(
    client: httpx.Client,
    url: str,
    params: dict[str, Any] | None = None,
    max_retries: int = 3,
) -> dict[str, Any]:
    """GET with linear backoff on network errors, 429, and 5xx."""
    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            response = client.get(url, params=params)
            if response.status_code == 429 or response.status_code >= 500:
                raise httpx.HTTPStatusError(
                    f"Transient HTTP {response.status_code}",
                    request=response.request,
                    response=response,
                )
            response.raise_for_status()
            return response.json()
        except (httpx.RequestError, httpx.HTTPStatusError) as exc:
            last_error = exc
            if attempt < max_retries:
                sleep_seconds = 1.5 * attempt
                logger.warning(
                    "Request failed (%s). Retrying in %.1fs (%d/%d)...",
                    exc,
                    sleep_seconds,
                    attempt,
                    max_retries,
                )
                time.sleep(sleep_seconds)
    raise RuntimeError(f"Failed to fetch {url} after {max_retries} attempts: {last_error}")


def _is_valid_article(article: dict[str, Any]) -> bool:
    if article.get("draft", False):
        return False
    body = article.get("body")
    return isinstance(body, str) and bool(body.strip())


def fetch_articles(
    base_url: str,
    locale: str = "en-us",
    max_articles: int = 50,
    ensure_youtube_topic: bool = True,
) -> list[dict[str, Any]]:
    """Fetch published articles, paginating until `max_articles`."""
    if max_articles < 1:
        return []

    articles_by_id: dict[str, dict[str, Any]] = {}
    next_url: str | None = (
        f"{base_url.rstrip('/')}/api/v2/help_center/{locale}/articles.json"
    )
    params: dict[str, Any] | None = {"per_page": 100, "page": 1}

    with httpx.Client(headers=DEFAULT_HEADERS, timeout=30.0, follow_redirects=True) as client:
        while next_url and len(articles_by_id) < max_articles:
            logger.info("Fetching %s ...", next_url)
            payload = _get_json_with_retry(client, next_url, params=params)
            params = None 

            page_articles = payload.get("articles") or []
            for article in page_articles:
                if not _is_valid_article(article):
                    continue
                aid = str(article["id"])
                if aid not in articles_by_id:
                    articles_by_id[aid] = article
                    if len(articles_by_id) >= max_articles:
                        break

            next_url = payload.get("next_page")

        if ensure_youtube_topic:
            # Guarantee YouTube 
            search_url = f"{base_url.rstrip('/')}/api/v2/help_center/articles/search.json"
            try:
                search_payload = _get_json_with_retry(
                    client,
                    search_url,
                    params={"query": "youtube", "locale": locale, "per_page": 10},
                )
                added_yt = 0
                for result in search_payload.get("results") or []:
                    title = (result.get("title") or "").lower()
                    if "youtube" not in title or not _is_valid_article(result):
                        continue
                    aid = str(result["id"])
                    if aid not in articles_by_id:
                        articles_by_id[aid] = result
                        added_yt += 1
                        if added_yt >= YOUTUBE_SUPPLEMENT_LIMIT:
                            break
                logger.info("Supplemented %d YouTube-related article(s).", added_yt)
            except RuntimeError as exc:
                logger.warning("Could not query YouTube search supplement: %s", exc)

    articles = list(articles_by_id.values())
    logger.info("Fetched %d published articles.", len(articles))
    return articles


def save_cleaned_articles(
    raw_articles: list[dict[str, Any]],
    output_dir: Path,
) -> list[CleanedArticle]:
    """Write each article to `<slug>.md`, de-duplicating slugs."""
    output_dir.mkdir(parents=True, exist_ok=True)
    used_slugs: set[str] = set()
    cleaned_list: list[CleanedArticle] = []

    for raw in raw_articles:
        cleaned = clean_article(raw)
        slug = cleaned.slug
        if slug in used_slugs:
            slug = f"{slug}-{cleaned.article_id}"
            cleaned = replace(cleaned, slug=slug)
        used_slugs.add(slug)

        file_path = output_dir / f"{slug}.md"
        file_path.write_text(cleaned.markdown, encoding="utf-8")
        cleaned_list.append(replace(cleaned, file_path=file_path))

    return cleaned_list


def scrape_and_save(settings: Settings) -> list[CleanedArticle]:
    raw_articles = fetch_articles(
        base_url=settings.zendesk_base_url,
        locale=settings.zendesk_locale,
        max_articles=settings.max_articles,
    )
    cleaned = save_cleaned_articles(raw_articles, settings.output_dir)
    logger.info(
        "Saved %d clean Markdown articles to %s",
        len(cleaned),
        settings.output_dir.resolve(),
    )
    return cleaned


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    settings = Settings.from_env(require_api_key=False)
    articles = scrape_and_save(settings)

    yt_articles = [
        a for a in articles if "youtube" in a.title.lower() or "youtube" in a.slug.lower()
    ]
    print(f"\nScraped & saved: {len(articles)} articles -> {settings.output_dir}")
    print(f"YouTube-related articles found: {len(yt_articles)}")
    for yt in yt_articles:
        print(f"  - {yt.file_path} ({yt.html_url})")


if __name__ == "__main__":
    main()
