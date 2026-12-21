"""Optionally append daily job summaries to a public GitHub Gist."""

from __future__ import annotations

import logging

import httpx

logger = logging.getLogger(__name__)
GIST_FILENAME = "daily-sync-log.md"
GIST_API_URL = "https://api.github.com/gists/{gist_id}"


def publish_run_log(summary: str, gist_id: str, github_token: str) -> str | None:
    """Append a run summary line to the configured Gist and return its HTML URL."""
    if not gist_id or not github_token:
        return None

    headers = {
        "Authorization": f"Bearer {github_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    url = GIST_API_URL.format(gist_id=gist_id)

    try:
        with httpx.Client(headers=headers, timeout=20.0) as client:
            resp = client.get(url)
            resp.raise_for_status()
            data = resp.json()
            files = data.get("files") or {}
            existing = ""
            if GIST_FILENAME in files:
                existing = (files[GIST_FILENAME].get("content") or "").strip()

            header = "# Daily KB Sync Logs\n"
            body = existing if existing else header
            updated_content = f"{body}\n\n{summary.strip()}\n"

            patch_resp = client.patch(
                url,
                json={"files": {GIST_FILENAME: {"content": updated_content}}},
            )
            patch_resp.raise_for_status()
            html_url = patch_resp.json().get("html_url")
            logger.info("Published run log to Gist: %s", html_url)
            return html_url
    except httpx.HTTPError as exc:
        logger.warning("Failed to publish run log to GitHub Gist: %s", exc)
        return None
