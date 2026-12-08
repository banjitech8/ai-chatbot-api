"""Week 3 — chatbot API with persistent memory (AI Engineering 90-day plan).

Builds on Week 2 in the same repo, same file. The only change:
memory no longer lives in the server's memory — it lives in a
small SQLite database file, so restarting the server does NOT
wipe it.

How it works:
- Each chat has a session_id (default "default"). Send the same
  session_id with every message in one conversation.
- Every message is saved to chat_memory.db (SQLite, built into
  Python — no new package to install) in the project folder.
- On each new message the server loads the last 10 messages
  (5 back-and-forths) for that session from the database and
  sends that history to OpenAI — so follow-up questions make
  sense, even after a restart.
- POST /reset clears one session's saved history.
- GET /history?session_id=default shows what is saved, without
  calling OpenAI — handy for proving the memory survived a restart.

The proof this week is different from Week 2: send two messages,
stop the server with Ctrl+C, start it again, and ask the follow-up
again. In Week 2 it would forget. In Week 3 it remembers.

Requires: Python 3.11, an OpenAI API key.
  pip install fastapi uvicorn openai
  set OPENAI_API_KEY=sk-...        (Windows PowerShell: $env:OPENAI_API_KEY="sk-...")
  uvicorn main:app --reload
  Open http://127.0.0.1:8000/docs to try it.
"""
import os
import sqlite3
from pathlib import Path

from fastapi import FastAPI
from openai import OpenAI
from pydantic import BaseModel

app = FastAPI(title="Week 3 Chatbot API — with persistent memory")
client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))

# How many messages to remember per session (5 exchanges).
MAX_HISTORY = 10

# SQLite file next to main.py, so it travels with the project
# and survives a server restart. Override with CHAT_DB_PATH
# if you ever want it somewhere else.
DB_PATH = Path(os.environ.get("CHAT_DB_PATH", Path(__file__).parent / "chat_memory.db"))


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL
        )"""
    )
    return conn


def load_history(session_id: str) -> list[dict]:
    """Last MAX_HISTORY messages for one session, oldest first."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT role, content FROM messages WHERE session_id = ?"
            " ORDER BY id DESC LIMIT ?",
            (session_id, MAX_HISTORY),
        ).fetchall()
    return [{"role": role, "content": content} for role, content in reversed(rows)]


def save_message(session_id: str, role: str, content: str) -> None:
    with _connect() as conn:
        conn.execute(
            "INSERT INTO messages (session_id, role, content) VALUES (?, ?, ?)",
            (session_id, role, content),
        )
        # Keep only the most recent messages, so the history never
        # grows forever (and never blows up the token bill).
        conn.execute(
            "DELETE FROM messages WHERE session_id = ? AND id NOT IN"
            " (SELECT id FROM messages WHERE session_id = ?"
            "  ORDER BY id DESC LIMIT ?)",
            (session_id, session_id, MAX_HISTORY),
        )


def clear_session(session_id: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))


class ChatRequest(BaseModel):
    message: str
    session_id: str = "default"


class ChatResponse(BaseModel):
    reply: str
    session_id: str
    messages_remembered: int


class ResetRequest(BaseModel):
    session_id: str = "default"


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    history = load_history(req.session_id)
    history.append({"role": "user", "content": req.message})

    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": "You are a helpful assistant. Answer briefly."},
            *history,
        ],
    )
    reply = response.choices[0].message.content or ""
    save_message(req.session_id, "user", req.message)
    save_message(req.session_id, "assistant", reply)

    return ChatResponse(
        reply=reply,
        session_id=req.session_id,
        messages_remembered=len(load_history(req.session_id)),
    )


@app.post("/reset")
def reset(req: ResetRequest):
    clear_session(req.session_id)
    return {"status": "ok", "session_id": req.session_id, "message": "memory cleared"}


@app.get("/history")
def history(session_id: str = "default"):
    messages = load_history(session_id)
    return {"session_id": session_id, "messages": messages, "count": len(messages)}
