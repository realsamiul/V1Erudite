"""V1 Erudite — FastAPI application.

Deployment target: Vercel (serverless Python) and any ASGI host. No database, no session
store: the conversation lives in the browser. That is deliberate. Storing a 17-year-old's
family income in a SQLite file on a shared host is a liability the product does not need,
and the ledger is read-only so there is nothing to persist.

Routes:
  GET  /              the chat page
  POST /api/chat      one turn
  GET  /api/health    liveness + ledger stats
  GET  /api/coverage  what the product can answer, for the UI
"""
from __future__ import annotations

import os
import time

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

from . import agent, ledger as ledger_mod
from .retrieve import Index

app = FastAPI(title="Erudite", docs_url=None, redoc_url=None, openapi_url=None)

_LEDGER = None
_INDEX = None
_TODAY = None
_TTL = 300  # seconds; the ledger is a file, so this is only to avoid re-stat per request


def state():
    global _LEDGER, _INDEX, _TODAY, _LOADED_AT
    now = time.time()
    if _LEDGER is None or (now - _LOADED_AT) > _TTL:
        _LEDGER = ledger_mod.load()
        _TODAY = ledger_mod.today()
        _INDEX = Index(_LEDGER, _TODAY)
        _LOADED_AT = now
    return _LEDGER, _INDEX, _TODAY


_LOADED_AT = 0.0


@app.get("/api/health")
def health():
    try:
        L, _, T = state()
        return {"ok": True, "rows": len(L), "schools": L.schools(), "today": T,
                "model": agent.MODEL, "model_enabled": bool(agent.API_KEY and not agent.NO_MODEL)}
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": f"{type(e).__name__}: {e}"}, status_code=500)


@app.get("/api/coverage")
def coverage():
    L, _, T = state()
    by_school: dict[str, int] = {}
    for c in L.usable(T):
        by_school[c.school] = by_school.get(c.school, 0) + 1
    schools = {s.upper() if len(s) <= 3 else s.capitalize(): n
               for s, n in by_school.items() if s not in ("visa", "usapp", "essay", "aid")}
    return {
        "schools": schools,
        "wells": {"visa": by_school.get("visa", 0), "usapp": by_school.get("usapp", 0),
                  "essay": by_school.get("essay", 0), "aid": by_school.get("aid", 0)},
        "total_rows": len(L),
        "citable_rows": len(L.usable(T)),
    }


@app.post("/api/chat")
async def chat(request: Request):
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        return JSONResponse({"error": "invalid json"}, status_code=400)
    message = str(body.get("message", "")).strip()[:1200]
    if not message:
        return JSONResponse({"error": "empty message"}, status_code=400)
    history = body.get("history") or []
    if not isinstance(history, list):
        history = []

    L, _, T = state()
    session = agent.Session(id="web")
    t0 = time.time()
    try:
        # one follow-up of context is enough to resolve "what about Duke?" and costs nothing
        ctx = ""
        for h in history[-2:]:
            if isinstance(h, dict) and h.get("role") == "user":
                ctx += str(h.get("text", ""))[:200] + " "
        out = await agent.run_turn(session, message, L, T)
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"internal: {type(e).__name__}"}, status_code=500)

    return {
        "text": out.text,
        "kind": out.kind,
        "route": out.route,
        "refusal": out.refusal,
        "model": out.model_used,
        "latency_ms": int((time.time() - t0) * 1000),
        "cites": out.cites[:12],
        "footnotes": [
            {"n": f.n, "claim_id": f.claim_id, "shown": f.shown, "status": f.status,
             "grade": f.grade, "accessed": f.accessed, "valid_until": f.valid_until,
             "sources": f.sources, "caveat": f.caveat}
            for f in out.footnotes
        ],
        "events": out.events[:8],
    }


@app.get("/", response_class=HTMLResponse)
def index():
    path = os.path.join(os.path.dirname(__file__), "static", "index.html")
    with open(path, encoding="utf-8") as fh:
        return fh.read()
