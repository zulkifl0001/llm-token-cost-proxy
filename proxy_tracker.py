import json
import sqlite3
import time
import re
from urllib.parse import unquote
from mitmproxy import http

DB_NAME = "gemini_tokens.db"

# Pricing per 1 Million Tokens (USD)
RATES = {
    "gemini-pro": {
        "input_per_m": 1.25,
        "output_per_m": 5.00
    },
    "gemini-flash": {
        "input_per_m": 0.075,
        "output_per_m": 0.30
    }
}

ACTIVE_MODEL = "gemini-pro"

def init_db():
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS chats (
            chat_id TEXT PRIMARY KEY,
            title TEXT,
            created_at REAL,
            updated_at REAL
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT,
            timestamp REAL,
            user_prompt TEXT,
            model_response TEXT,
            input_tokens INTEGER,
            output_tokens INTEGER,
            total_tokens INTEGER,
            input_cost REAL,
            output_cost REAL,
            total_cost REAL,
            FOREIGN KEY(chat_id) REFERENCES chats(chat_id)
        )
    """)
    conn.commit()
    conn.close()

init_db()

def estimate_gemini_tokens(text: str) -> int:
    if not text:
        return 0
    has_code = any(c in text for c in "{}[]()<>=;")
    ratio = 3.0 if has_code else 4.0
    return max(1, round(len(text.strip()) / ratio))

def calculate_cost(input_tokens: int, output_tokens: int, model: str = "gemini-pro"):
    rates = RATES.get(model, RATES["gemini-pro"])
    in_cost = (input_tokens / 1_000_000) * rates["input_per_m"]
    out_cost = (output_tokens / 1_000_000) * rates["output_per_m"]
    return round(in_cost, 6), round(out_cost, 6), round(in_cost + out_cost, 6)

def extract_clean_prompt(raw_body: str) -> str:
    """Finds user prompt text inside Gemini request bodies."""
    if not raw_body:
        return ""
    
    decoded = unquote(unquote(raw_body))
    
    # Ignore background tracking/telemetry RPCs
    if any(rpc in decoded for rpc in ["Te6DCf", "ku4Jyf", "ozz5Z", "K4WWud", "o30O0e", "CNgdBe", "whPPme", "cYRIkd", "sJBwce", "aPya6c"]):
        return ""

    match = re.search(r'\[\["([^"\\]*(?:\\.[^"\\]*)*)",\s*0\s*,', decoded)
    if match:
        try:
            return bytes(match.group(1), "utf-8").decode("unicode_escape").strip()
        except Exception:
            return match.group(1).strip()
            
    match_alt = re.search(r'\[\[\\?"([^"\\]{2,})\\?",\s*0', decoded)
    if match_alt:
        try:
            return bytes(match_alt.group(1), "utf-8").decode("unicode_escape").strip()
        except Exception:
            return match_alt.group(1).strip()

    return ""

def extract_clean_response(raw_resp: str) -> str:
    """Extracts purely human completion text by parsing nested JSON chunks."""
    if not raw_resp:
        return ""
    
    # 1. Parse line by line across streaming RPC chunks
    lines = raw_resp.split("\n")
    candidates = []

    for line in lines:
        line = line.strip()
        if not line or line.startswith(")]}'") or line.isdigit():
            continue

        try:
            # Check if line is a valid JSON chunk array
            parsed_chunk = json.loads(line)
            if isinstance(parsed_chunk, list):
                for item in parsed_chunk:
                    if isinstance(item, list) and len(item) > 2 and isinstance(item[2], str):
                        # Inner RPC envelope is a JSON string
                        inner_str = item[2]
                        try:
                            inner_json = json.loads(inner_str)
                            # Extract message list from inner structure
                            if isinstance(inner_json, list) and len(inner_json) > 4 and isinstance(inner_json[4], list):
                                for block in inner_json[4]:
                                    if isinstance(block, list) and len(block) > 1 and isinstance(block[1], list):
                                        text_content = block[1][0]
                                        if isinstance(text_content, str) and text_content.strip():
                                            candidates.append(text_content.strip())
                        except Exception:
                            pass
        except Exception:
            pass

    if candidates:
        # Take the longest (final aggregated) completion text
        return max(candidates, key=len)

    # 2. Regex fallback for rc_ candidate blocks
    try:
        rc_matches = re.findall(r'\["rc_[a-zA-Z0-9]+",\s*\["((?:[^"\\]|\\.)*)"\]', raw_resp, re.DOTALL)
        if rc_matches:
            longest = max(rc_matches, key=len)
            clean = bytes(longest, "utf-8").decode("unicode_escape").replace("\\n", "\n")
            return clean.strip()
    except Exception:
        pass

    return ""

class GeminiInterceptor:
    def __init__(self):
        self.pending_requests = {}

    def request(self, flow: http.HTTPFlow):
        if "gemini.google.com" in flow.request.pretty_host:
            content = flow.request.get_text()
            prompt = extract_clean_prompt(content)

            if prompt:
                referer = flow.request.headers.get("referer", "")
                match = re.search(r"/app/([a-zA-Z0-9_-]+)", referer)
                chat_id = match.group(1) if match else "general_session"

                print(f"\n[INTERCEPTED PROMPT] -> {prompt[:60]}...")
                self.pending_requests[flow.id] = {
                    "chat_id": chat_id,
                    "prompt": prompt,
                    "timestamp": time.time()
                }

    def response(self, flow: http.HTTPFlow):
        if flow.id in self.pending_requests:
            req_data = self.pending_requests.pop(flow.id)
            clean_reply = extract_clean_response(flow.response.get_text())

            if not clean_reply:
                clean_reply = "[Response text could not be extracted]"

            user_prompt = req_data["prompt"]
            model_response = clean_reply
            chat_id = req_data["chat_id"]
            ts = req_data["timestamp"]

            in_tokens = estimate_gemini_tokens(user_prompt)
            out_tokens = estimate_gemini_tokens(model_response)
            total_tokens = in_tokens + out_tokens
            in_cost, out_cost, total_cost = calculate_cost(in_tokens, out_tokens, ACTIVE_MODEL)

            conn = sqlite3.connect(DB_NAME)
            cur = conn.cursor()

            cur.execute("""
                INSERT INTO chats (chat_id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET updated_at = excluded.updated_at
            """, (chat_id, user_prompt[:40] + ("..." if len(user_prompt) > 40 else ""), ts, ts))

            cur.execute("""
                INSERT INTO messages (
                    chat_id, timestamp, user_prompt, model_response,
                    input_tokens, output_tokens, total_tokens,
                    input_cost, output_cost, total_cost
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                chat_id, ts, user_prompt, model_response,
                in_tokens, out_tokens, total_tokens,
                in_cost, out_cost, total_cost
            ))

            conn.commit()
            conn.close()
            print(f"[LOGGED SUCCESS] Chat: {chat_id} | In: {in_tokens} tkn | Out: {out_tokens} tkn | Total: {total_tokens} tkn | Cost: ${total_cost:.5f}")

addons = [GeminiInterceptor()]