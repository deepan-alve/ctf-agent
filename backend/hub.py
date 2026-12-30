"""Team hub: one shared board so several machines split a CTF and never double-solve.

Each machine runs a team runner (backend/team.py) that asks the hub for the next
unclaimed challenge, works it, and reports the flag back. The hub keeps a board,
hands each challenge to one machine at a time (a lease), and marks solved ones so
nobody repeats them. A shared token keeps outsiders out.

Run on the always-on server (biriyani):
    CTF_TEAM_TOKEN=... ctf-hub --port 9000
Seed it from a CTFd site, or POST a challenge list to /team/seed.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from pathlib import Path
from typing import Any

import click
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from backend.fleet import Fleet
from backend.tracing import write_board

STATIC = Path(__file__).parent / "dashboard_static"

LEASE_S = 20 * 60          # a claim a machine stops renewing frees after this
MACHINE_GONE_S = 3 * 60    # a machine silent this long drops off the roster


def _now() -> float:
    return time.time()


class Board:
    """The shared state: every challenge's status, guarded by one lock."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = asyncio.Lock()
        self.data: dict[str, Any] = self._load()
        self.machines: dict[str, float] = {}  # name -> last seen

    def _load(self) -> dict[str, Any]:
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {"competition": "", "challenges": {}}

    def _save(self) -> None:
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data))
            tmp.replace(self.path)
        except OSError:
            pass

    def _available(self, c: dict[str, Any]) -> bool:
        if c.get("status") == "solved":
            return False
        if c.get("status") == "claimed" and (c.get("lease") or 0) > _now():
            return False  # someone holds a live claim
        return True

    def seed(self, competition: str, challenges: list[dict[str, Any]]) -> int:
        """Add or update challenges without disturbing claims or solves."""
        if competition:
            self.data["competition"] = competition
        board = self.data.setdefault("challenges", {})
        added = 0
        for ch in challenges:
            name = str(ch.get("name") or "").strip()
            if not name:
                continue
            row = board.setdefault(name, {"status": "open", "tries": 0})
            row["category"] = ch.get("category") or row.get("category", "")
            row["value"] = int(ch.get("value") or row.get("value", 0))
            if ch.get("folder"):
                row["folder"] = ch["folder"]
            if ch.get("solved") and row.get("status") != "solved":
                row.update(status="solved", solved_by=ch.get("solved_by") or "the site", at=_now())
            added += 1
        self._save()
        return added

    def claim(self, machine: str) -> dict[str, Any] | None:
        """Hand the caller the best unclaimed, unsolved challenge, and lease it to them."""
        board = self.data.get("challenges", {})
        free = [(n, c) for n, c in board.items() if self._available(c)]
        if not free:
            return None
        # Fewest tries first (spread the work), then the most valuable.
        free.sort(key=lambda nc: (nc[1].get("tries", 0), -(nc[1].get("value") or 0), nc[0]))
        name, c = free[0]
        c.update(status="claimed", by=machine, lease=_now() + LEASE_S, tries=c.get("tries", 0) + 1)
        self._save()
        return {"name": name, "category": c.get("category", ""), "value": c.get("value", 0),
                "folder": c.get("folder", ""), "lease": LEASE_S}

    def heartbeat(self, machine: str, name: str) -> bool:
        c = self.data.get("challenges", {}).get(name)
        if c and c.get("by") == machine and c.get("status") == "claimed":
            c["lease"] = _now() + LEASE_S
            self._save()
            return True
        return False

    def solved(self, machine: str, name: str, flag: str) -> None:
        c = self.data.get("challenges", {}).setdefault(name, {"tries": 1})
        c.update(status="solved", solved_by=machine, flag=flag, at=_now())
        self._save()

    def release(self, machine: str, name: str) -> None:
        """A runner gave up without a flag: free it for the next machine."""
        c = self.data.get("challenges", {}).get(name)
        if c and c.get("by") == machine and c.get("status") == "claimed":
            c.update(status="open", lease=0)
            self._save()

    def seen(self, machine: str) -> None:
        if machine:
            self.machines[machine] = _now()

    def view(self) -> dict[str, Any]:
        board = self.data.get("challenges", {})
        live = {m: t for m, t in self.machines.items() if _now() - t < MACHINE_GONE_S}
        rows = []
        for name, c in board.items():
            status = c.get("status", "open")
            if status == "claimed" and (c.get("lease") or 0) <= _now():
                status = "open"  # the lease lapsed
            rows.append({"name": name, "category": c.get("category", ""), "value": c.get("value", 0),
                         "status": status, "by": c.get("by", "") if status == "claimed" else "",
                         "solved_by": c.get("solved_by", ""), "flag": c.get("flag", ""), "tries": c.get("tries", 0)})
        rows.sort(key=lambda r: (r["status"] != "solved", r["category"], -r["value"], r["name"]))
        solved = [r for r in rows if r["status"] == "solved"]
        return {
            "competition": self.data.get("competition", ""),
            "challenges": rows,
            "machines": sorted(live),
            "totals": {"total": len(rows), "solved": len(solved),
                       "points": sum(r["value"] for r in solved),
                       "points_total": sum(r["value"] for r in rows),
                       "claimed": sum(1 for r in rows if r["status"] == "claimed")},
        }


# Traces carry text from hostile challenge servers; the pages build DOM nodes, never
# HTML strings, and this policy stops anything that would still slip through.
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)

TOKEN_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Team dashboard</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{background:#131314;color:#f1f1f2;font-family:system-ui,sans-serif;display:grid;place-items:center;min-height:100vh;margin:0}
form{display:flex;gap:8px}input{padding:9px 12px;border-radius:8px;border:1px solid #3b3b3f;background:#19191a;color:#f1f1f2;min-width:260px}
button{padding:9px 16px;border-radius:8px;border:0;background:#b23a5b;color:#fff;font-weight:600}h1{font-weight:650}</style></head>
<body><div><h1>CTF team dashboard</h1><p style="color:#929298">Enter the team token to watch everyone's agents.</p>
<form method="get" action="/"><input name="token" type="password" placeholder="team token" autofocus><button>Open</button></form></div></body></html>"""


def create_hub(work_dir: Path, token: str) -> FastAPI:
    app = FastAPI(title="CTF Team Hub", docs_url=None, redoc_url=None, openapi_url=None)
    work = Path(work_dir)
    logs = work / "logs"
    for d in (logs, work / "challenges", work / "writeups"):
        d.mkdir(parents=True, exist_ok=True)
    board = Board(work / "board-state.json")
    fleet = Fleet(logs, work / "challenges", work / "writeups")

    def _publish() -> None:
        """Write logs/board.json so the shared dashboard lists the team's challenges."""
        rows = board.view()["challenges"]
        stubs = [{"name": r["name"], "category": r["category"], "value": r["value"]} for r in rows]
        solved = {r["name"] for r in rows if r["status"] == "solved"}
        write_board(stubs, solved, str(logs), board.data.get("competition", ""))

    async def _guard(request: Request) -> dict[str, Any]:
        sent = request.headers.get("x-team-token", "")
        body: dict[str, Any] = {}
        if request.method == "POST":
            try:
                body = await request.json()
            except ValueError:
                body = {}
        if not sent:
            sent = str(body.get("token", ""))
        if not token or sent != token:
            raise HTTPException(403, "Bad or missing team token.")
        return body

    # The browser dashboard is gated by a cookie set from ?token=; the runner API below
    # keeps its own header/body token check.
    @app.middleware("http")
    async def gate(request: Request, call_next):
        path = request.url.path
        if path.startswith("/team/"):
            return await call_next(request)
        q = request.query_params.get("token")
        if q is not None and q == token:
            resp = await call_next(request)
            resp.set_cookie("tt", token, max_age=7 * 86400, httponly=True, samesite="lax")
            return resp
        if request.cookies.get("tt") == token:
            return await call_next(request)
        if path.startswith("/api/") or path.startswith("/static/"):
            return JSONResponse({"detail": "token required"}, status_code=403)
        return HTMLResponse(TOKEN_PAGE, status_code=401)

    # ---- runner API ---------------------------------------------------------

    @app.post("/team/claim")
    async def claim(request: Request) -> Response:
        body = await _guard(request)
        machine = str(body.get("machine") or "someone")
        async with board.lock:
            board.seen(machine)
            got = board.claim(machine)
            _publish()
        return JSONResponse({"challenge": got})

    @app.post("/team/heartbeat")
    async def heartbeat(request: Request) -> Response:
        body = await _guard(request)
        machine, name = str(body.get("machine") or ""), str(body.get("challenge") or "")
        async with board.lock:
            board.seen(machine)
            ok = board.heartbeat(machine, name)
        return JSONResponse({"ok": ok})

    @app.post("/team/solved")
    async def solved(request: Request) -> Response:
        body = await _guard(request)
        machine, name, flag = str(body.get("machine") or ""), str(body.get("challenge") or ""), str(body.get("flag") or "")
        async with board.lock:
            board.seen(machine)
            board.solved(machine, name, flag)
            _publish()
        return JSONResponse({"ok": True})

    @app.post("/team/release")
    async def release(request: Request) -> Response:
        body = await _guard(request)
        machine, name = str(body.get("machine") or ""), str(body.get("challenge") or "")
        async with board.lock:
            board.seen(machine)
            board.release(machine, name)
            _publish()
        return JSONResponse({"ok": True})

    @app.post("/team/seed")
    async def seed(request: Request) -> Response:
        body = await _guard(request)
        async with board.lock:
            n = board.seed(str(body.get("competition") or ""), body.get("challenges") or [])
            _publish()
        return JSONResponse({"ok": True, "challenges": n})

    @app.post("/team/board")
    @app.get("/team/board")
    async def view(request: Request) -> Response:
        await _guard(request)
        async with board.lock:
            return JSONResponse(board.view())

    @app.post("/team/trace")
    async def trace_in(request: Request) -> Response:
        """A runner streams one agent's whole trace file; store it tagged by machine."""
        body = await _guard(request)
        machine = str(body.get("machine") or "someone")
        name, content = str(body.get("name") or ""), str(body.get("content") or "")
        if not name.startswith("trace-") or "/" in name or ".." in name:
            raise HTTPException(400, "bad trace name")
        board.seen(machine)
        safe = re.sub(r"[^A-Za-z0-9._-]", "-", machine)[:40] or "someone"
        out = []
        for line in content.splitlines():
            try:
                e = json.loads(line)
                if isinstance(e, dict) and e.get("type") == "open":
                    e["machine"] = machine
                out.append(json.dumps(e))
            except ValueError:
                out.append(line)
        # keep the trace-*.jsonl glob working: trace-<machine>--<rest>
        (logs / f"trace-{safe}--{name[len('trace-'):]}.jsonl").write_text("\n".join(out) + "\n")
        return JSONResponse({"ok": True})

    # ---- the shared, read-only team dashboard -------------------------------

    @app.get("/api/state")
    def api_state() -> Response:
        return JSONResponse({**fleet.state(), "demo": False, "team": True, "solve": ""},
                            headers={"Cache-Control": "no-cache"})

    @app.get("/api/live")
    def api_live() -> Response:
        return JSONResponse(fleet.live(), headers={"Cache-Control": "no-cache"})

    @app.get("/api/trace/{agent_id}")
    def api_trace(agent_id: str, after: int = 0) -> Response:
        trace = fleet.trace(agent_id, after)
        if trace is None:
            raise HTTPException(404, "No such agent")
        return JSONResponse(trace, headers={"Cache-Control": "no-cache"})

    @app.get("/api/lanes")
    def api_lanes(challenge: str) -> Response:
        return JSONResponse(fleet.lanes(challenge), headers={"Cache-Control": "no-cache"})

    @app.get("/api/writeups")
    def api_writeups() -> Response:
        return JSONResponse({"writeups": fleet.writeup_list()})

    @app.get("/api/writeups/{name}")
    def api_writeup(name: str) -> Response:
        text = fleet.writeup(name)
        if text is None:
            raise HTTPException(404, "No such writeup")
        return JSONResponse({"name": name, "text": text})

    @app.get("/api/team")
    def api_team() -> Response:
        return JSONResponse(board.view())

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/{page:path}")
    def page(page: str) -> Response:
        if page.startswith(("api/", "team/", "static/")):
            raise HTTPException(404, "No such endpoint")
        return FileResponse(STATIC / "index.html", headers={
            "Content-Security-Policy": CSP, "Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff",
        })

    _publish()
    return app


@click.command()
@click.option("--port", default=9000, type=int, help="Port to listen on")
@click.option("--host", default="0.0.0.0", help="Bind address (0.0.0.0 so teammates can reach it)")
@click.option("--work", "work_dir", default="hub-data", type=click.Path(path_type=Path), help="Folder for the board and streamed traces")
def run(port: int, host: str, work_dir: Path) -> None:
    """Start the team hub and its shared dashboard. Set CTF_TEAM_TOKEN first."""
    import uvicorn

    token = os.environ.get("CTF_TEAM_TOKEN", "")
    if not token:
        raise SystemExit("Set CTF_TEAM_TOKEN (a shared secret your team uses to connect).")
    click.echo(f"Team hub + dashboard on http://{host}:{port}  (data: {work_dir})")
    uvicorn.run(create_hub(work_dir, token), host=host, port=port, log_level="warning")


if __name__ == "__main__":
    run()
