"""Dashboard server: every agent, what it is doing, and what it found.

Reads the files the solvers write (see backend/fleet.py), so it is decoupled
from the solver process: it works during a run and afterwards for review.

Run:  ctf-dash               live, over logs/
      ctf-dash --demo        a simulated CTF, to see the pages with a full floor
Env:  CTF_LOGS_DIR (default logs/), CTF_DASH_PORT (default 8008)
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import click
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from backend.fleet import Fleet

STATIC = Path(__file__).parent / "dashboard_static"

# Traces hold text from hostile challenge servers. The pages build DOM nodes, never
# HTML strings, and this policy stops anything that would still get through.
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


def _etagged(request: Request, body: dict[str, Any], *, ignore: str = "") -> Response:
    """Send JSON, or 304 when nothing but `ignore` changed since the last poll."""
    digest = hashlib.sha1(
        json.dumps({k: v for k, v in body.items() if k != ignore}).encode(), usedforsecurity=False
    ).hexdigest()
    headers = {"ETag": f'"{digest}"', "Cache-Control": "no-cache"}
    if request.headers.get("if-none-match") == headers["ETag"]:
        return Response(status_code=304, headers=headers)
    return JSONResponse(body, headers=headers)


def create_app(fleet: Fleet, demo: bool = False) -> FastAPI:
    app = FastAPI(title="CTF Agent", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/api/state")
    def api_state(request: Request) -> Response:
        return _etagged(request, {**fleet.state(), "demo": demo}, ignore="now")

    @app.get("/api/lanes")
    def api_lanes(request: Request, challenge: str) -> Response:
        return _etagged(request, fleet.lanes(challenge))

    @app.get("/api/trace/{agent_id}")
    def api_trace(agent_id: str, after: int = 0) -> Response:
        trace = fleet.trace(agent_id, after)
        if trace is None:
            raise HTTPException(404, "No such agent")
        return JSONResponse(trace, headers={"Cache-Control": "no-cache"})

    @app.get("/api/writeups")
    def api_writeups() -> Response:
        return JSONResponse({"writeups": fleet.writeup_list()})

    @app.get("/api/writeups/{name}")
    def api_writeup(name: str) -> Response:
        text = fleet.writeup(name)
        if text is None:
            raise HTTPException(404, "No such writeup")
        return JSONResponse({"name": name, "text": text})

    # The previous single-page dashboard, kept at /v1 with the two calls it makes.
    @app.get("/api/runs")
    def api_runs() -> Response:
        state = fleet.state()
        runs = [_v1_run(a, state["flags"]) for a in state["agents"]]
        totals = state["totals"]
        return JSONResponse({
            "runs": runs, "logs_dir": str(fleet.logs),
            "solved": sum(1 for r in runs if r["status"] == "solved"),
            "running": totals["working"] + totals["waiting"], "done": totals["done"],
            "tokens": totals["tokens_in"] + totals["tokens_out"], "cost": totals["cost"],
        })

    @app.get("/api/run/{name}")
    def api_run(name: str) -> Response:
        agent_id = name.removesuffix(".jsonl")
        trace = fleet.trace(agent_id)
        state = fleet.state()
        agent = next((a for a in state["agents"] if a["id"] == agent_id), None)
        if trace is None or agent is None:
            raise HTTPException(404, "not found")
        return JSONResponse({"file": name, "summary": _v1_run(agent, state["flags"]), "events": trace["events"]})

    @app.get("/v1")
    def v1() -> Response:
        return FileResponse(STATIC / "v1.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/{page:path}")
    def page(page: str) -> Response:
        if page.startswith("api/"):
            raise HTTPException(404, "No such endpoint")
        return FileResponse(STATIC / "index.html", headers={
            "Content-Security-Policy": CSP, "Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff",
        })

    return app


def _v1_run(a: dict[str, Any], flags: list[dict[str, Any]]) -> dict[str, Any]:
    status = {"found": "solved", "handed_over": "refusal", "gave_up": "gave_up", "failed": "error",
              "working": "in_progress", "waiting": "in_progress", "starting": "in_progress"}
    return {
        "file": f"{a['id']}.jsonl", "challenge": a["challenge"], "model": a["spec"],
        "status": status.get(a["status"], "gave_up"),
        "flag": next((f["flag"] for f in flags if a["id"] in f["agents"]), None),
        "steps": a["steps"], "cost_usd": a["cost"], "events": a["steps"], "last_ts": a["last"],
        "last_label": (a["doing"] or {}).get("tool", ""),
        "tokens": a["tokens_in"] + a["tokens_out"], "tokens_out": a["tokens_out"],
    }


app = create_app(Fleet(Path(os.environ.get("CTF_LOGS_DIR", "logs")), Path("challenges"), Path("writeups")))


@click.command()
@click.option("--port", default=lambda: int(os.environ.get("CTF_DASH_PORT", "8008")), type=int, help="Port (8008)")
@click.option("--logs", default=None, type=click.Path(path_type=Path), help="Trace folder (logs/)")
@click.option("--demo", is_flag=True, help="Show a simulated CTF. Touches none of your files.")
def run(port: int, logs: Path | None, demo: bool) -> None:
    """Watch every agent: who is working, on what, and what they found."""
    import uvicorn

    target = app
    if demo:
        from backend.demo import start_demo

        target = create_app(start_demo(), demo=True)
    elif logs:
        target = create_app(Fleet(logs, Path("challenges"), Path("writeups")))
    click.echo(f"Dashboard: http://127.0.0.1:{port}" + ("  (demo data)" if demo else ""))
    uvicorn.run(target, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    run()
