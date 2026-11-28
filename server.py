import sqlite3
import time
from fastapi import FastAPI
from fastapi.responses import HTMLResponse

app = FastAPI()
DB_NAME = "gemini_tokens.db"

@app.get("/api/chats")
def get_chats():
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.execute("""
        SELECT c.chat_id, c.title, c.updated_at,
               COUNT(m.id) as message_count,
               SUM(m.total_tokens) as chat_tokens,
               SUM(m.total_cost) as chat_cost
        FROM chats c
        LEFT JOIN messages m ON c.chat_id = m.chat_id
        GROUP BY c.chat_id
        ORDER BY c.updated_at DESC
    """)
    chats = [{
        "chat_id": r[0],
        "title": r[1] or "Conversation",
        "updated_at": time.strftime("%Y-%m-%d %H:%M", time.localtime(r[2])),
        "message_count": r[3],
        "tokens": r[4] or 0,
        "cost": round(r[5] or 0.0, 5)
    } for r in cur.fetchall()]
    conn.close()
    return chats

@app.get("/api/chats/{chat_id}/messages")
def get_chat_messages(chat_id: str):
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.execute("""
        SELECT id, timestamp, user_prompt, model_response,
               input_tokens, output_tokens, total_tokens, total_cost
        FROM messages
        WHERE chat_id = ?
        ORDER BY id ASC
    """, (chat_id,))
    
    messages = [{
        "id": r[0],
        "time": time.strftime("%H:%M:%S", time.localtime(r[1])),
        "user_prompt": r[2],
        "model_response": r[3],
        "input_tokens": r[4],
        "output_tokens": r[5],
        "total_tokens": r[6],
        "cost": f"${r[7]:.5f}"
    } for r in cur.fetchall()]
    conn.close()
    return messages

@app.get("/", response_class=HTMLResponse)
def index():
    return """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Gemini Thread & Cost Tracker</title>
        <style>
            * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
            body { display: flex; height: 100vh; background: #0f172a; color: #e2e8f0; }
            #sidebar { width: 320px; border-right: 1px solid #334155; display: flex; flex-direction: column; background: #1e293b; }
            .sidebar-header { padding: 16px; border-bottom: 1px solid #334155; font-size: 14px; font-weight: bold; }
            #chat-list { flex: 1; overflow-y: auto; }
            .chat-item { padding: 12px 16px; border-bottom: 1px solid #334155; cursor: pointer; transition: background 0.2s; }
            .chat-item:hover, .chat-item.active { background: #334155; }
            .chat-title { font-size: 13px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
            .chat-meta { font-size: 11px; color: #94a3b8; display: flex; justify-content: space-between; margin-top: 4px; }
            #main { flex: 1; display: flex; flex-direction: column; }
            #top-bar { padding: 16px; border-bottom: 1px solid #334155; display: flex; justify-content: space-between; background: #1e293b; }
            #messages-container { flex: 1; overflow-y: auto; padding: 20px; display: flex; flex-direction: column; gap: 16px; }
            .msg-turn { background: #1e293b; border-radius: 8px; border: 1px solid #334155; padding: 14px; }
            .turn-meta { display: flex; justify-content: space-between; font-size: 11px; color: #38bdf8; margin-bottom: 8px; font-weight: 600; }
            .prompt-box { background: #0f172a; padding: 10px; border-radius: 6px; font-size: 13px; margin-bottom: 10px; white-space: pre-wrap; }
            .response-box { font-size: 13px; color: #cbd5e1; white-space: pre-wrap; line-height: 1.5; }
        </style>
    </head>
    <body>
        <div id="sidebar">
            <div class="sidebar-header">Conversations & Cost</div>
            <div id="chat-list"></div>
        </div>
        <div id="main">
            <div id="top-bar">
                <span id="active-chat-title" style="font-weight: 600;">Select a chat</span>
                <span id="active-chat-cost" style="color: #4ade80; font-weight: bold;"></span>
            </div>
            <div id="messages-container"></div>
        </div>

        <script>
            let currentChatId = null;

            async function loadChats() {
                const res = await fetch('/api/chats');
                const chats = await res.json();
                const list = document.getElementById('chat-list');
                
                list.innerHTML = chats.map(c => `
                    <div class="chat-item ${c.chat_id === currentChatId ? 'active' : ''}" onclick="selectChat('${c.chat_id}', '${c.title.replace(/'/g, "\\'")}', '$${c.cost}')">
                        <div class="chat-title">${c.title}</div>
                        <div class="chat-meta">
                            <span>${c.tokens.toLocaleString()} tokens</span>
                            <span style="color: #4ade80;">$${c.cost}</span>
                        </div>
                    </div>
                `).join('');

                if (!currentChatId && chats.length > 0) {
                    selectChat(chats[0].chat_id, chats[0].title, '$' + chats[0].cost);
                }
            }

            async function selectChat(chatId, title, cost) {
                currentChatId = chatId;
                document.getElementById('active-chat-title').innerText = title;
                document.getElementById('active-chat-cost').innerText = `Total Cost: ${cost}`;
                
                const res = await fetch(`/api/chats/${chatId}/messages`);
                const msgs = await res.json();
                const container = document.getElementById('messages-container');

                container.innerHTML = msgs.map(m => `
                    <div class="msg-turn">
                        <div class="turn-meta">
                            <span>Turn Cost: ${m.cost} (${m.total_tokens.toLocaleString()} tokens: ${m.input_tokens}↑ / ${m.output_tokens}↓)</span>
                            <span>${m.time}</span>
                        </div>
                        <div class="prompt-box"><strong>Prompt:</strong> ${m.user_prompt}</div>
                        <div class="response-box"><strong>Reply:</strong> ${m.model_response}</div>
                    </div>
                `).join('');
            }

            loadChats();
            setInterval(loadChats, 4000);
        </script>
    </body>
    </html>
    """