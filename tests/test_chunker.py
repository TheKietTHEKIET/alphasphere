"""Unit tests for token counting and sliding-window chunk estimation."""

from __future__ import annotations

import pytest

from src.chunker import count_tokens, estimate_chunks


@pytest.mark.parametrize(
    ("tokens", "max_tokens", "overlap", "expected"),
    [
        (0, 500, 100, 0),
        (1, 500, 100, 1),
        (500, 500, 100, 1),
        (501, 500, 100, 2),
        (900, 500, 100, 2),
        (901, 500, 100, 3),
        (1300, 500, 100, 3),
    ],
)
def test_estimate_chunks_boundaries(
    tokens: int, max_tokens: int, overlap: int, expected: int
) -> None:
    assert estimate_chunks(tokens, max_tokens, overlap) == expected


@pytest.mark.parametrize(
    ("tokens", "max_tokens", "overlap"),
    [
        (-1, 500, 100),
        (100, 0, 0),
        (100, 500, -1),
        (100, 500, 500),
        (100, 500, 600),
    ],
)
def test_estimate_chunks_rejects_invalid_arguments(
    tokens: int, max_tokens: int, overlap: int
) -> None:
    with pytest.raises(ValueError):
        estimate_chunks(tokens, max_tokens, overlap)


def test_count_tokens_handles_empty_and_normal_text() -> None:
    assert count_tokens("") == 0
    assert count_tokens("How do I add a YouTube video?") > 0
