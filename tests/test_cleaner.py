"""Unit tests for HTML-to-Markdown cleaning and article normalization."""

from __future__ import annotations

from src.cleaner import (
    clean_article,
    compute_content_hash,
    html_to_clean_markdown,
    slugify,
)


def test_removes_scripts_nav_social_and_ad_iframes() -> None:
    html = """
    <nav class="breadcrumbs"><a href="/hc">Home</a></nav>
    <div class="social-share"><a href="#">Share</a></div>
    <script>alert("xss")</script>
    <style>.hidden { display: none; }</style>
    <iframe src="https://ads.example.com/banner"></iframe>
    <p>Useful content stays.</p>
    """
    md = html_to_clean_markdown(html)

    assert "Useful content stays." in md
    assert "Home" not in md
    assert "Share" not in md
    assert "alert(" not in md
    assert "display: none" not in md
    assert "ads.example.com" not in md


def test_preserves_headings_code_blocks_and_relative_links() -> None:
    html = """
    <h2>Setup Guide</h2>
    <p>Read the <a href="/hc/en-us/articles/123-intro">intro doc</a> first.</p>
    <pre><code class="language-bash">docker run --rm -e API_KEY=x app main.py</code></pre>
    <iframe src="https://www.youtube.com/embed/abc123"></iframe>
    """
    md = html_to_clean_markdown(html)

    assert "## Setup Guide" in md
    assert "[intro doc](/hc/en-us/articles/123-intro)" in md
    assert "```bash\ndocker run --rm -e API_KEY=x app main.py\n```" in md
    assert "https://www.youtube.com/embed/abc123" in md


def test_merges_adjacent_strong_tags() -> None:
    html = "<p>Click <strong>GET</strong><strong>Request</strong> to continue.</p>"
    md = html_to_clean_markdown(html)

    assert "****" not in md
    assert "**GET Request**" in md


def test_clean_article_includes_citation_header_and_deterministic_hash() -> None:
    raw = {
        "id": 360051014713,
        "title": "How to Use YouTube with OptiSigns!",
        "html_url": "https://support.optisigns.com/hc/en-us/articles/360051014713",
        "updated_at": "2026-11-25T18:07:32Z",
        "body": "<h2>Overview</h2><p>Paste your link and click Save.</p>",
    }

    first = clean_article(raw)
    second = clean_article(raw)
    modified = clean_article({**raw, "body": "<p>Updated instructions.</p>"})

    assert first.article_id == "360051014713"
    assert first.slug == "how-to-use-youtube-with-optisigns"
    assert "Article URL: https://support.optisigns.com/hc/en-us/articles/360051014713" in first.markdown
    assert "Article ID: 360051014713" in first.markdown
    assert "Last Updated: 2026-11-25T18:07:32Z" in first.markdown
    assert first.content_hash == second.content_hash
    assert first.content_hash == compute_content_hash(first.markdown)
    assert first.content_hash != modified.content_hash


def test_slugify_handles_punctuation_and_empty_input() -> None:
    assert slugify("  Hello, World! (v2.0)  ") == "hello-world-v2-0"
    assert slugify("!!!", fallback="article-99") == "article-99"
