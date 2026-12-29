"""FastAPI dashboard over solver trace logs.

Reads the JSONL traces SolverTracer writes to logs/ (live, as solves run) and
serves a single-page dashboard. Decoupled from the solver process: it works
during a run and afterwards for review.

Run:  ctf-dash        (or: uvicorn backend.dashboard:app --port 8008)
Env:  CTF_LOGS_DIR (default logs/), CTF_DASH_PORT (default 8008)
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse

LOGS_DIR = Path(os.environ.get("CTF_LOGS_DIR", "logs"))
INDEX = Path(__file__).parent / "dashboard_static" / "index.html"

app = FastAPI(title="CTF Agent Dashboard")


def _read_events(path: Path) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    try:
        for line in path.read_text(errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except Exception:
                continue
    except Exception:
        pass
    return events


def _summarize(path: Path) -> dict[str, Any]:
    events = _read_events(path)
    challenge = ""
    model = ""
    status = "in_progress"
    flag: str | None = None
    steps = 0
    cost = 0.0
    last_ts = 0.0
    last_label = ""
    tokens_in = 0
    tokens_out = 0
    tokens_cached = 0

    for e in events:
        t = e.get("type")
        if isinstance(e.get("ts"), (int, float)):
            last_ts = e["ts"]
        if t == "start":
            challenge = e.get("challenge", challenge)
            model = e.get("model", model)
        if isinstance(e.get("step"), int):
            steps = max(steps, e["step"])
        if isinstance(e.get("cost_usd"), (int, float)):
            cost = max(cost, float(e["cost_usd"]))
        if t == "usage":
            tokens_in += int(e.get("input_tokens", 0) or 0)
            tokens_out += int(e.get("output_tokens", 0) or 0)
            tokens_cached += int(e.get("cache_read_tokens", 0) or 0)
        if t == "tool_call":
            last_label = f"call {e.get('tool', '?')}"
        elif t == "tool_result":
            last_label = f"result {e.get('tool', '?')}"
        elif t == "refusal_detected":
            last_label = "refusal detected"
        if t == "flag_confirmed" or (t == "finish" and e.get("status") == "flag_found"):
            status = "solved"
            flag = e.get("flag") or flag
        elif t == "finish" and status != "solved":
            s = e.get("status")
            if s == "gave_up":
                status = "gave_up"
            elif s == "refusal":
                status = "refusal"
            elif s in ("error", "quota_error"):
                status = "error"

    if not challenge:
        challenge = path.stem.replace("trace-", "")
    return {
        "file": path.name,
        "challenge": challenge,
        "model": model,
        "status": status,
        "flag": flag,
        "steps": steps,
        "cost_usd": round(cost, 4),
        "events": len(events),
        "last_ts": last_ts,
        "last_label": last_label,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "tokens_cached": tokens_cached,
        "tokens": tokens_in + tokens_cached + tokens_out,
    }


@app.get("/api/runs")
def api_runs() -> JSONResponse:
    if not LOGS_DIR.exists():
        return JSONResponse({"runs": [], "logs_dir": str(LOGS_DIR)})
    files = sorted(LOGS_DIR.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    runs = [_summarize(p) for p in files]
    now = time.time()
    terminal = ("solved", "gave_up", "refusal", "error")
    return JSONResponse(
        {
            "runs": runs,
            "logs_dir": str(LOGS_DIR),
            "solved": sum(1 for r in runs if r["status"] == "solved"),
            "running": sum(1 for r in runs if r["status"] == "in_progress" and now - r["last_ts"] < 25),
            "done": sum(1 for r in runs if r["status"] in terminal),
            "tokens_in": sum(r["tokens_in"] for r in runs),
            "tokens_out": sum(r["tokens_out"] for r in runs),
            "tokens_cached": sum(r["tokens_cached"] for r in runs),
            "tokens": sum(r["tokens"] for r in runs),
            "cost": round(sum(r["cost_usd"] for r in runs), 4),
        }
    )


@app.get("/api/run/{name}")
def api_run(name: str) -> JSONResponse:
    if "/" in name or ".." in name or not name.endswith(".jsonl"):
        raise HTTPException(400, "bad name")
    path = LOGS_DIR / name
    if not path.exists():
        raise HTTPException(404, "not found")
    return JSONResponse({"file": name, "summary": _summarize(path), "events": _read_events(path)})


@app.get("/")
def index() -> HTMLResponse:
    if INDEX.exists():
        return HTMLResponse(INDEX.read_text())
    return HTMLResponse("<h1>dashboard_static/index.html missing</h1>", status_code=500)


def run() -> None:
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("CTF_DASH_PORT", "8008")))
