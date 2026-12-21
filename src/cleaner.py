"""Convert Zendesk article HTML into clean Markdown."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup, Tag
from markdownify import MarkdownConverter

STRIP_TAGS = (
    "script",
    "style",
    "nav",
    "aside",
    "footer",
    "header",
    "noscript",
    "svg",
    "form",
    "button",
)

# class/id tokens marking nav, ads, or social widgets
NOISE_ATTR_PATTERN = re.compile(
    r"(^|[-_\s])(ads?|advert|advertisement|social|share|breadcrumb|breadcrumbs|"
    r"sidebar|cookie|navbar|navigation|promo|banner|related-articles|article-votes|"
    r"article-subscribe|comment-form)($|[-_\s])",
    re.IGNORECASE,
)

CODE_LANG_PATTERN = re.compile(r"(?:language|lang)-([a-zA-Z0-9_+-]+)")


@dataclass(frozen=True)
class CleanedArticle:

    article_id: str
    title: str
    slug: str
    html_url: str
    updated_at: str
    markdown: str
    content_hash: str
    file_path: Path | None = None


class _CleanMarkdownConverter(MarkdownConverter):
    """Emit fenced code blocks with language hints."""

    def convert_pre(self, el: Tag, text: str, parent_tags: set[str] | None = None) -> str:
        if not text:
            return ""
        code_el = el.find("code")
        lang = _extract_code_language(code_el) or _extract_code_language(el)
        code_text = el.get_text() if code_el is None else code_el.get_text()
        code_text = code_text.strip("\n")
        return f"\n\n```{lang}\n{code_text}\n```\n\n"


def _extract_code_language(tag: Tag | None) -> str:
    if tag is None:
        return ""
    classes = tag.get("class") or []
    for cls in classes:
        match = CODE_LANG_PATTERN.search(str(cls))
        if match:
            return match.group(1).lower()
    return ""


def _is_noise_element(tag: Tag) -> bool:
    role = str(tag.get("role") or "").lower()
    if role in {"navigation", "banner", "complementary", "contentinfo"}:
        return True

    classes = " ".join(str(c) for c in (tag.get("class") or []))
    element_id = str(tag.get("id") or "")
    combined = f"{classes} {element_id}".strip()
    if combined and NOISE_ATTR_PATTERN.search(combined):
        return True
    return False


def slugify(text: str, fallback: str = "article", max_length: int = 80) -> str:
    """Return a filesystem-safe lowercase slug."""
    normalized = unicodedata.normalize("NFKD", text or "")
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")
    if not slug:
        slug = fallback
    if len(slug) > max_length:
        slug = slug[:max_length].rstrip("-")
    return slug or fallback


def compute_content_hash(content: str) -> str:
    """Short SHA-256 fingerprint used for change detection."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:12]


def html_to_clean_markdown(html: str) -> str:

    if not html or not html.strip():
        return ""

    soup = BeautifulSoup(html, "html.parser")

    for tag_name in STRIP_TAGS:
        for el in soup.find_all(tag_name):
            el.decompose()

    noise_tags = [
        el for el in soup.find_all(True) if isinstance(el, Tag) and _is_noise_element(el)
    ]
    for el in noise_tags:
        if not el.decomposed:  
            el.decompose()

    # Keep video embeds as links, drop other iframes.
    for iframe in soup.find_all("iframe"):
        src = str(iframe.get("src") or "").strip()
        if src and any(host in src.lower() for host in ("youtube.com", "youtu.be", "vimeo.com")):
            link = soup.new_tag("a", href=src)
            link.string = f"Embedded Video ({src})"
            iframe.replace_with(link)
        else:
            iframe.decompose()

    for pre in soup.find_all("pre"):
        for br in pre.find_all("br"):
            br.replace_with("\n")

    for a_tag in soup.find_all("a"):
        if not a_tag.get_text(strip=True) and a_tag.find("img") is None:
            a_tag.decompose()

    converter = _CleanMarkdownConverter(
        heading_style="ATX",
        bullets="-",
        strong_em_symbol="*",
    )
    markdown = converter.convert_soup(soup)

    markdown = markdown.replace("\u00a0", " ")
    markdown = markdown.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in markdown.split("\n")]
    markdown = "\n".join(lines)
    # Merge adjacent 
    markdown = re.sub(r"(?<=\S)\*\*\*\*(?=\S)", " ", markdown)
    markdown = re.sub(r"\n{3,}", "\n\n", markdown).strip()

    return markdown


def clean_article(raw_article: dict[str, Any]) -> CleanedArticle:
    """Build Markdown with an `Article URL:` header used for citations."""
    article_id = str(raw_article["id"])
    title = (raw_article.get("title") or f"Article {article_id}").strip()
    html_url = (raw_article.get("html_url") or "").strip()
    updated_at = (
        raw_article.get("edited_at") or raw_article.get("updated_at") or ""
    ).strip()
    raw_body = raw_article.get("body") or ""

    body_md = html_to_clean_markdown(raw_body)
    slug = slugify(title, fallback=f"article-{article_id}")

    header_lines = [
        f"# {title}",
        "",
        f"Article URL: {html_url}",
        f"Article ID: {article_id}",
        f"Last Updated: {updated_at}",
        "",
        "---",
        "",
        "",
    ]
    full_markdown = "\n".join(header_lines) + body_md + "\n"
    content_hash = compute_content_hash(full_markdown)

    return CleanedArticle(
        article_id=article_id,
        title=title,
        slug=slug,
        html_url=html_url,
        updated_at=updated_at,
        markdown=full_markdown,
        content_hash=content_hash,
    )
