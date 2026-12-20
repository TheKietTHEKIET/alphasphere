from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    api_key: str
    store_name: str
    store_display_name: str
    zendesk_base_url: str
    zendesk_locale: str
    max_articles: int
    output_dir: Path
    max_tokens_per_chunk: int
    max_overlap_tokens: int
    github_gist_id: str
    github_token: str

    @classmethod
    def from_env(cls, require_api_key: bool = True) -> "Settings":
        load_dotenv()

        api_key = (
            os.getenv("API_KEY") or os.getenv("GEMINI_API_KEY") or ""
        ).strip()
        if require_api_key and (
            not api_key or api_key.startswith("paste_your_") or api_key.startswith("your_")
        ):
            raise ValueError(
                "Missing valid API_KEY (or GEMINI_API_KEY). "
                "Set it in your environment or .env file."
            )

        return cls(
            api_key=api_key,
            store_name=os.getenv("FILE_SEARCH_STORE_NAME", "").strip(),
            store_display_name=os.getenv(
                "FILE_SEARCH_STORE_DISPLAY_NAME", "kb-support-store"
            ).strip(),
            zendesk_base_url=os.getenv(
                "ZENDESK_BASE_URL", "https://support.optisigns.com"
            ).rstrip("/"),
            zendesk_locale=os.getenv("ZENDESK_LOCALE", "en-us").strip(),
            max_articles=int(os.getenv("MAX_ARTICLES", "50")),
            output_dir=Path(os.getenv("OUTPUT_DIR", "data/articles")),
            max_tokens_per_chunk=int(os.getenv("MAX_TOKENS_PER_CHUNK", "500")),
            max_overlap_tokens=int(os.getenv("MAX_OVERLAP_TOKENS", "100")),
            github_gist_id=os.getenv("GITHUB_GIST_ID", "").strip(),
            github_token=os.getenv("GITHUB_TOKEN", "").strip(),
        )
