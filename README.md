# alphasphere

Automated pipeline that scrapes support articles into clean Markdown, performs stateless delta sync to a **Gemini File Search Store** via API, and runs daily in Docker.

## Chunking Strategy

- **Method:** Gemini File Search `white_space_config` chunking (`max_tokens_per_chunk=500`, `max_overlap_tokens=100`).
- **Why 500 / 100:** Gemini caps `white_space_config.max_tokens_per_chunk` at `512`. Using `500` tokens with a `100`-token overlap (~20%) keeps step-by-step troubleshooting instructions and the `Article URL:` header intact across chunk boundaries while maintaining focused retrieval.
- **Chunk logging:** Gemini performs chunking server-side and does not return the final server chunk count. Logs report a **local estimate** computed with `tiktoken` (`cl100k_base`) using the same sliding-window parameters (`500` / `100`), labeled explicitly as `estimated`.

## Setup & Run Locally (Steps 1–2)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.sample .env   # set API_KEY (or GEMINI_API_KEY)

python -m src.scraper
python -m src.vector_store
```

After the first upload, copy the printed resource name (`fileSearchStores/...`) into `FILE_SEARCH_STORE_NAME` in `.env` so subsequent runs target the same store.

## Daily Job & Logs

- **Daily Job Logs (Public Gist):** https://gist.github.com/TheKietTHEKIET/529f4776112dee0530330c3091c217dd

*(Sections for `main.py` / Docker, tests, and assistant screenshot will be completed in Steps 4–5.)*
