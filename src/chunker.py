"""Local token and chunk estimates for Markdown articles."""

from __future__ import annotations

import math
from functools import lru_cache

import tiktoken


@lru_cache(maxsize=1)
def _encoding() -> tiktoken.Encoding:
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    """Count tokens using the cl100k_base encoding."""
    return len(_encoding().encode(text or ""))


def estimate_chunks(tokens: int, max_tokens: int = 500, overlap: int = 100) -> int:
    """Estimate chunks using a sliding window; this is not the server count."""
    if tokens < 0:
        raise ValueError("tokens must be non-negative")
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")
    if overlap < 0 or overlap >= max_tokens:
        raise ValueError("overlap must be non-negative and smaller than max_tokens")
    if tokens == 0:
        return 0
    if tokens <= max_tokens:
        return 1
    return 1 + math.ceil((tokens - max_tokens) / (max_tokens - overlap))
