# LLM Token & Cost Observability Proxy

A lightweight local observability proxy and web dashboard for tracking Gemini web/RPC prompt traffic, token usage, and estimated USD spend in real time.

## Components

- **`proxy_tracker.py`:** `mitmproxy` addon that intercepts Gemini RPC requests/responses, parses user prompts and aggregated model completions, estimates input/output tokens, calculates per-turn USD cost, and persists conversation history to SQLite (`gemini_tokens.db`).
- **`server.py`:** FastAPI backend + dark-mode web UI serving conversation lists (`/api/chats`), per-turn message breakdowns (`/api/chats/{chat_id}/messages`), and live session cost totals.

## Usage

1. Install dependencies:
   ```bash
   pip install mitmproxy fastapi uvicorn
   ```
2. Start the `mitmproxy` interceptor:
   ```bash
   mitmdump -s proxy_tracker.py
   ```
3. Start the FastAPI dashboard:
   ```bash
   uvicorn server:app --reload --port 8000
   ```
4. Open `http://127.0.0.1:8000` in your browser.
