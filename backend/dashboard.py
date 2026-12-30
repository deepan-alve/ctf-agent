"""Dashboard server: every agent, what it is doing, and what it found.

Reads the files the solvers write (see backend/fleet.py), so it is decoupled
from the solver process: it works during a run and afterwards for review.

The only things it can change are your saved CTF sites (backend/sites.py). It answers
this computer only, and it takes changes only from its own pages.

Run:  ctf-dash               live, over logs/
      ctf-dash --demo        a simulated CTF, to see the pages with a full floor
Env:  CTF_LOGS_DIR (default logs/), CTF_DASH_PORT (default 8008)
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shlex
import shutil
import sys
import time
import zipfile
from collections.abc import Awaitable
from pathlib import Path
from typing import Any

import click
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from backend import control as control_mod
from backend.config import Settings
from backend.dock import Dock
from backend.fleet import Fleet
from backend.launch import selectable_models, start_solve
from backend.limits import Limits, deepseek_credit
from backend.sites import Sites, default_path

LOCAL_HOSTS = ("127.0.0.1", "localhost")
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


def _allowed(request: Request) -> bool:
    """Keep other websites out: this server has no password, and any open tab can call it.

    A page that points its own domain at 127.0.0.1 shows that domain in Host. A page that
    posts across sites shows its own address in Origin, and it cannot send JSON.
    """
    host = request.headers.get("host", "")
    if host.rsplit(":", 1)[0] not in LOCAL_HOSTS:
        return False
    if request.method in ("GET", "HEAD"):
        return True
    origin = request.headers.get("origin")
    return (origin is None or origin == f"http://{host}") and request.headers.get("content-type") == "application/json"


def create_app(fleet: Fleet, sites: Sites, limits: Limits, dock: Any, demo: bool = False,
               settings: Settings | None = None) -> FastAPI:
    app = FastAPI(title="CTF Agent", docs_url=None, redoc_url=None, openapi_url=None)
    solve = _solve_command()
    # Controls act on real local processes, so they are off in the demo.
    controllable = settings is not None and not demo

    @app.middleware("http")
    async def only_this_computer(request: Request, call_next):
        if not _allowed(request):
            return JSONResponse({"detail": "Open the dashboard at 127.0.0.1 or localhost."}, status_code=403)
        response = await call_next(request)
        # Make the browser revalidate the JS/CSS every load (a cheap 304 when nothing
        # changed), so a new version is never hidden behind a stale cached module.
        if request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/api/state")
    def api_state(request: Request) -> Response:
        return _etagged(request, {**fleet.state(), "demo": demo, "solve": solve}, ignore="now")

    @app.get("/api/live")
    def api_live(request: Request) -> Response:
        return _etagged(request, fleet.live())

    @app.get("/api/system")
    async def api_system(stats: bool = False) -> Response:
        heard = await run_in_threadpool(fleet.limits)
        return JSONResponse({"docker": await dock.read(stats), "limits": limits.read(heard),
                             "credit": await deepseek_credit(settings) if settings else None},
                            headers={"Cache-Control": "no-store"})

    @app.post("/api/limits/{maker}")
    async def api_limits(maker: str) -> Response:
        if maker not in limits.ask:
            raise HTTPException(404, "No such plan")
        await limits.refresh(maker)
        return JSONResponse({"limits": limits.read(await run_in_threadpool(fleet.limits), ask=False)})

    @app.get("/api/sites")
    def api_sites(request: Request) -> Response:
        return _etagged(request, {"sites": sites.listing(), "folder": str(sites.challenges)})

    @app.post("/api/sites")
    async def api_add_site(request: Request) -> Response:
        return await _change(sites.add(await _body(request)))

    @app.patch("/api/sites/{site_id}")
    async def api_change_site(site_id: str, request: Request) -> Response:
        return await _change(sites.change(site_id, await _body(request)))

    @app.delete("/api/sites/{site_id}")
    async def api_remove_site(site_id: str) -> Response:
        async def remove() -> dict[str, Any]:
            sites.remove(site_id)
            return {"removed": True}
        return await _change(remove())

    @app.post("/api/sites/{site_id}/check")
    async def api_check_site(site_id: str) -> Response:
        return await _change(sites.check(site_id))

    @app.post("/api/sites/{site_id}/pull")
    async def api_pull_site(site_id: str) -> Response:
        async def pull() -> dict[str, Any]:
            return sites.pull(site_id)
        return await _change(pull())

    @app.get("/api/lanes")
    def api_lanes(request: Request, challenge: str) -> Response:
        return _etagged(request, fleet.lanes(challenge))

    @app.get("/api/trace/{agent_id}")
    def api_trace(agent_id: str, after: int = 0) -> Response:
        trace = fleet.trace(agent_id, after)
        if trace is None:
            raise HTTPException(404, "No such agent")
        return JSONResponse(trace, headers={"Cache-Control": "no-cache"})

    @app.get("/api/models")
    def api_models() -> Response:
        return JSONResponse({"models": selectable_models(settings) if settings else [], "controllable": controllable})

    @app.post("/api/agents/{agent_id}/control")
    async def api_control(agent_id: str, request: Request) -> Response:
        """Talk to or steer one running agent: say, pause, resume, end, model."""
        if not controllable:
            return JSONResponse({"ok": False, "error": "The demo's agents are not real, so controls are off."})
        body = await _body(request)
        do = str(body.get("do") or "")
        if do not in ("say", "pause", "resume", "end", "model"):
            raise HTTPException(400, "Unknown control")
        proc = fleet.control_proc(agent_id)
        if not proc:
            raise HTTPException(404, "No such agent")
        extra = {k: body[k] for k in ("text", "model") if k in body}
        result = await control_mod.ask(proc, agent_id, do, **extra)
        return JSONResponse(result)

    @app.post("/api/start")
    async def api_start(request: Request) -> Response:
        """Start a new agent on a challenge (the 'New agent' button)."""
        if not controllable:
            return JSONResponse({"started": False, "error": "The demo cannot start a real solve."})
        body = await _body(request)
        folder = str(body.get("folder") or "")
        if not folder:
            return JSONResponse({"started": False, "error": "Pick a challenge."})
        models = [m for m in (body.get("models") or []) if isinstance(m, str)] or None
        if models is None:
            from backend.models import DEFAULT_MODELS
            models = list(DEFAULT_MODELS)
        result = await run_in_threadpool(
            start_solve,
            challenge_dir=folder,
            logs_dir=str(fleet.logs),
            models=models,
            no_submit=bool(body.get("no_submit")),
            site=str(body.get("site") or ""),
            first_message=str(body.get("say") or ""),
        )
        return JSONResponse(result)

    @app.get("/api/writeups")
    def api_writeups() -> Response:
        return JSONResponse({"writeups": fleet.writeup_list()})

    @app.get("/api/writeups/{name}")
    def api_writeup(name: str) -> Response:
        text = fleet.writeup(name)
        if text is None:
            raise HTTPException(404, "No such writeup")
        return JSONResponse({"name": name, "text": text})

    @app.get("/api/competitions/{name}/export")
    def api_export(name: str) -> Response:
        """A shareable zip of one competition: a summary, its writeups and challenge briefs."""
        body = _export_zip(fleet, name)
        if body is None:
            raise HTTPException(404, "No such competition")
        fname = (_slug(name) or "competition") + ".zip"
        return Response(body, media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{fname}"'})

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


def _slug(s: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", (s or "").lower())).strip("-")


def _export_zip(fleet: Fleet, competition: str) -> bytes | None:
    """Build a shareable zip for one competition: a summary, its writeups, challenge briefs."""
    state = fleet.state()
    chals = [c for c in state["challenges"] if (c.get("competition") or "Local") == competition]
    if not chals:
        return None
    newest: dict[str, str] = {}
    for w in fleet.writeup_list():
        newest.setdefault(w["title"], w["name"])  # the list is newest-first
    solved = [c for c in chals if c["state"] == "accepted"]
    lines = [
        f"# {competition}", "",
        f"- Solved: {len(solved)} / {len(chals)}",
        f"- Points: {sum(c['value'] for c in solved)} / {sum(c['value'] for c in chals)}",
        f"- Exported: {time.strftime('%Y-%m-%d %H:%M')}", "",
        "| Challenge | Category | Status | Points | Flag | Solved by |",
        "|---|---|---|---|---|---|",
    ]
    for c in sorted(chals, key=lambda c: (c["category"], -c["value"], c["name"])):
        who = (c.get("solver") or {}).get("label", "") if c["state"] == "accepted" else ""
        lines.append(f"| {c['name']} | {c['category']} | {c['state']} | {c['value']} | {c.get('flag') or ''} | {who} |")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("summary.md", "\n".join(lines) + "\n")
        for c in chals:
            slug = _slug(c["name"]) or "challenge"
            if c["state"] == "accepted" and (wu := newest.get(c["name"])):
                text = fleet.writeup(wu)
                if text:
                    z.writestr(f"writeups/{slug}.md", text)
            folder = c.get("folder")
            if folder:
                meta = Path(folder) / "metadata.yml"
                if meta.exists():
                    try:
                        z.writestr(f"challenges/{slug}/metadata.yml", meta.read_text())
                    except OSError:
                        pass
    return buf.getvalue()


def _solve_command() -> str:
    """How to start a solve from the project folder, with the same code this dashboard runs."""
    code = os.environ.get("PYTHONPATH")
    same = f"PYTHONPATH={shlex.quote(code)} " if code else ""
    if shutil.which("ctf-solve"):
        return f"{same}ctf-solve"
    script = Path(sys.executable).with_name("ctf-solve")
    if script.exists():
        return f"{same}{script.relative_to(Path.cwd()) if script.is_relative_to(Path.cwd()) else script}"
    return f"{same}python -m backend.cli"


async def _body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(400, "Send a JSON object")
    return body


async def _change(work: Awaitable[dict[str, Any]]) -> Response:
    """Answer a change to the sites. The reader can fix every one of these errors."""
    try:
        return JSONResponse(await work)
    except KeyError:
        raise HTTPException(404, "No such site") from None
    except ValueError as e:
        return JSONResponse({"saved": False, "error": str(e)})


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


def live_app(logs: Path) -> FastAPI:
    """The dashboard over this folder's own files."""
    settings = Settings()
    sites = Sites(default_path(), Path("challenges"))
    fleet = Fleet(logs, Path("challenges"), Path("writeups"), sites.solved)
    return create_app(fleet, sites, Limits(logs), Dock(settings), settings=settings)


@click.command()
@click.option("--port", default=lambda: int(os.environ.get("CTF_DASH_PORT", "8008")), type=int, help="Port (8008)")
@click.option("--logs", default=None, type=click.Path(path_type=Path), help="Trace folder (logs/)")
@click.option("--demo", is_flag=True, help="Show a simulated CTF. Touches none of your files.")
def run(port: int, logs: Path | None, demo: bool) -> None:
    """Watch every agent: who is working, on what, and what they found."""
    import uvicorn

    if demo:
        from backend.demo import start_demo

        target = create_app(*start_demo(), demo=True)
    else:
        target = live_app(logs or Path(os.environ.get("CTF_LOGS_DIR", "logs")))
    click.echo(f"Dashboard: http://127.0.0.1:{port}" + ("  (demo data)" if demo else ""))
    uvicorn.run(target, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    run()
