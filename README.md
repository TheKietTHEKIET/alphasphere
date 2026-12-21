# alphasphere

Single-run Python pipeline that scrapes published Help Center articles from `support.optisigns.com` into clean Markdown, performs stateless SHA-256 delta sync into a **Gemini File Search Store** via API, and runs daily in Docker.

## Setup & Run Locally

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.sample .env   # set API_KEY (or GEMINI_API_KEY)

# Run full pipeline (scrape -> clean -> delta sync -> summary log)
python main.py

# Run unit tests (offline)
pytest -v
```

### Run with Docker

```powershell
docker build -t kb-sync .
docker run --rm -e API_KEY=<your_key> -e FILE_SEARCH_STORE_NAME=<store_name> kb-sync main.py
```

`Dockerfile` uses `ENTRYPOINT ["python"]` and `CMD ["main.py"]`, so passing `main.py` explicitly or omitting it runs once and exits `0`. Leave `FILE_SEARCH_STORE_NAME` empty on the first run to auto-create a store and print its resource name (`fileSearchStores/...`).

## Chunking & Delta Strategy

- **Chunking:** Gemini File Search `white_space_config` (`max_tokens_per_chunk=500`, `max_overlap_tokens=100`). Gemini caps `max_tokens_per_chunk` at `512`; `500/100` (~20% overlap) preserves step-by-step instructions and the `Article URL:` header across chunk boundaries.
- **Chunk logging:** Gemini chunks server-side and does not return the final chunk count, so logs report a local `tiktoken` (`cl100k_base`) sliding-window estimate clearly marked `estimated`.
- **Stateless delta sync:** Each uploaded document stores `article_id` and a 12-char SHA-256 `content_hash` in Gemini `custom_metadata`. Every run lists remote documents and computes `added`, `updated` (delete old + upload new), `skipped`, and duplicate cleanup — no local database or state file needed. Upload initiation and operation polling are retried separately to avoid duplicate uploads on transient polling errors.

## Daily Job & Logs

- **Schedule:** Daily at `0 2 * * *` (02:00 UTC) running the Docker image on cloud cron.
- **Public job logs (Gist):** https://gist.github.com/TheKietTHEKIET/529f4776112dee0530330c3091c217dd

When `GITHUB_GIST_ID` and `GITHUB_TOKEN` (`gist` scope) are set, `main.py` appends each run's summary (`timestamp`, `added`, `updated`, `skipped`, embedded files/chunks, total in store) to `daily-sync-log.md`.

## Assistant Sanity Check

Google AI Studio's web UI does not currently allow attaching pre-created API `fileSearchStores/*` resources directly (and dragging files into the UI would bypass the mandatory API upload). `chat.py` queries the API-loaded store (`fileSearchStores/kbsupportstore-sl9kct8ocetx`) directly using `gemini-3.5-flash-lite` and the verbatim system prompt:

```powershell
python chat.py "How do I add a YouTube video?"
```

![Assistant Screenshot](docs/assistant_screenshot.png)
