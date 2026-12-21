"""Query the Gemini File Search Store using the verbatim OptiBot system prompt."""

from __future__ import annotations

import re
import sys
from typing import Any

from google import genai
from google.genai import types

from src.config import Settings

DEFAULT_MODEL = "gemini-3.5-flash-lite"

SYSTEM_PROMPT = """You are OptiBot, the customer-support bot for OptiSigns.com.
• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply."""

ARTICLE_URL_RE = re.compile(r"Article URL:\s*(https?://\S+)")


def _extract_grounding_sources(response: Any) -> tuple[list[str], list[str]]:
    """Return unique (article_urls, filenames) from Gemini File Search grounding metadata."""
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return [], []
    gm = getattr(candidates[0], "grounding_metadata", None)
    chunks = getattr(gm, "grounding_chunks", None) or []

    urls: list[str] = []
    titles: list[str] = []
    for chunk in chunks:
        rc = getattr(chunk, "retrieved_context", None)
        if not rc:
            continue
        title = (getattr(rc, "title", None) or "").strip()
        if title and title not in titles:
            titles.append(title)
        text = getattr(rc, "text", None) or ""
        for url in ARTICLE_URL_RE.findall(text):
            if url not in urls:
                urls.append(url)
    return urls[:3], titles[:3]


def ask(client: genai.Client, store_name: str, question: str, model: str) -> str:
    response = client.models.generate_content(
        model=model,
        contents=question,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            tools=[
                types.Tool(
                    file_search=types.FileSearch(file_search_store_names=[store_name])
                )
            ],
        ),
    )
    answer = (response.text or "").strip()
    urls, titles = _extract_grounding_sources(response)

    extra_lines: list[str] = []
    if "Article URL:" not in answer and urls:
        extra_lines.extend(f"Article URL: {url}" for url in urls)
    if titles:
        extra_lines.append(f"[Retrieved docs: {', '.join(titles)}]")

    if extra_lines:
        return f"{answer}\n\n" + "\n".join(extra_lines)
    return answer


def main() -> None:
    settings = Settings.from_env()
    if not settings.store_name:
        raise ValueError(
            "FILE_SEARCH_STORE_NAME is empty. Set it in .env after running src.vector_store."
        )

    model = DEFAULT_MODEL
    client = genai.Client(api_key=settings.api_key)

    if len(sys.argv) > 1:
        question = " ".join(sys.argv[1:]).strip()
        print(f"Store: {settings.store_name} | Model: {model}")
        print(f"Question: {question}\n")
        print("OptiBot:")
        print(ask(client, settings.store_name, question, model))
        return

    print(f"OptiBot CLI ({model}) — Store: {settings.store_name}")
    print("Type 'exit' or 'quit' to stop.\n")
    while True:
        try:
            question = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not question:
            continue
        if question.lower() in {"exit", "quit"}:
            break
        print(f"\nOptiBot:\n{ask(client, settings.store_name, question, model)}\n")


if __name__ == "__main__":
    main()
