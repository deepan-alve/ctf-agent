"""Team runner: one per machine. Pull the next challenge from the hub, solve it, report.

    CTF_TEAM_TOKEN=... ctf-team --hub http://biriyani:9000 --name laptop-deepan

Each runner claims one challenge at a time from the shared hub (backend/hub.py), so
three friends on three computers split the board and never solve the same thing twice.
A local challenge is solved from its folder; a CTFd one is pulled by name first.
"""

from __future__ import annotations

import asyncio
import logging
import os
import socket
from pathlib import Path
from typing import Any

import click
import httpx
from rich.console import Console

from backend.config import Settings
from backend.models import DEFAULT_MODELS

console = Console()
logger = logging.getLogger(__name__)

HEARTBEAT_S = 5 * 60
POLL_S = 20


async def _post(client: httpx.AsyncClient, hub: str, path: str, token: str, **body: Any) -> dict[str, Any]:
    try:
        r = await client.post(f"{hub.rstrip('/')}{path}", json={"token": token, **body},
                              headers={"x-team-token": token}, timeout=20)
        if r.status_code == 403:
            raise SystemExit("The hub rejected the team token. Check CTF_TEAM_TOKEN matches the hub's.")
        return r.json() if r.status_code == 200 else {}
    except httpx.HTTPError as e:
        console.print(f"[yellow]Hub unreachable ({e}); retrying.[/yellow]")
        return {}


async def _heartbeat(client, hub, token, machine, name, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=HEARTBEAT_S)
        except TimeoutError:
            await _post(client, hub, "/team/heartbeat", token, machine=machine, challenge=name)


async def _challenge_dir(settings: Settings, claim: dict[str, Any]) -> str | None:
    """Where the challenge's files are: a local folder, or pulled from CTFd by name."""
    if claim.get("folder") and (Path(claim["folder"]) / "metadata.yml").exists():
        return claim["folder"]
    from backend.platforms import get_platform
    platform = get_platform(settings)
    try:
        challenges = await platform.fetch_all_challenges()
        ch = next((c for c in challenges if c.get("name") == claim["name"]), None)
        if not ch:
            return None
        return await platform.pull_challenge(ch, "challenges")
    except Exception as e:
        console.print(f"[red]Could not pull {claim['name']}: {e}[/red]")
        return None
    finally:
        await platform.close()


async def _stream_traces(client, hub, token, machine, stop: asyncio.Event, logs: Path = Path("logs")) -> None:
    """Push this machine's new agent traces to the hub, so the team dashboard shows them."""
    baseline = {p.name for p in logs.glob("trace-*.jsonl")} if logs.exists() else set()
    sizes: dict[str, int] = {}

    async def flush() -> None:
        if not logs.exists():
            return
        for p in sorted(logs.glob("trace-*.jsonl")):
            if p.name in baseline:
                continue  # a trace from before this runner started
            try:
                sz = p.stat().st_size
            except OSError:
                continue
            if sizes.get(p.name) == sz:
                continue
            sizes[p.name] = sz
            try:
                content = p.read_text(errors="replace")
            except OSError:
                continue
            await _post(client, hub, "/team/trace", token, machine=machine, name=p.stem, content=content)

    while not stop.is_set():
        try:
            await flush()
        except Exception:
            pass
        try:
            await asyncio.wait_for(stop.wait(), timeout=3)
        except TimeoutError:
            pass
    try:
        await flush()  # one last push so the final state reaches the hub
    except Exception:
        pass


async def _solve(settings: Settings, client, hub, token, machine, claim, models, timeout_s) -> None:
    from backend.agents.swarm import ChallengeSwarm
    from backend.cost_tracker import CostTracker
    from backend.platforms import get_platform
    from backend.prompts import ChallengeMeta
    from backend.solver_base import FLAG_FOUND

    name = claim["name"]
    stop = asyncio.Event()
    beat = asyncio.create_task(_heartbeat(client, hub, token, machine, name, stop))
    try:
        challenge_dir = await _challenge_dir(settings, claim)
        if not challenge_dir:
            await _post(client, hub, "/team/release", token, machine=machine, challenge=name)
            return
        meta = ChallengeMeta.from_yaml(Path(challenge_dir) / "metadata.yml")
        swarm = ChallengeSwarm(challenge_dir=challenge_dir, meta=meta, ctfd=get_platform(settings),
                               cost_tracker=CostTracker(), settings=settings, model_specs=models)
        console.print(f"[bold]{name}[/bold] ({claim.get('category','?')}, {claim.get('value',0)} pts): working")
        try:
            result = await asyncio.wait_for(swarm.run(), timeout=timeout_s)
        except TimeoutError:
            swarm.kill()
            result = None
        if result and result.status == FLAG_FOUND:
            await _post(client, hub, "/team/solved", token, machine=machine, challenge=name, flag=result.flag or "")
            console.print(f"[green]SOLVED {name}: {result.flag}[/green]")
        else:
            await _post(client, hub, "/team/release", token, machine=machine, challenge=name)
            console.print(f"[yellow]{name}: no flag, released for someone else[/yellow]")
    finally:
        stop.set()
        await beat


async def _run(settings, hub, token, machine, models, timeout_s, once) -> None:
    from backend.governor import compute_budget
    from backend.sandbox import cleanup_orphan_containers, configure_semaphore

    budget = compute_budget(settings)
    settings.container_memory_limit = budget.per_container_memory
    settings.container_cpus = budget.per_container_cpus
    configure_semaphore(budget.max_concurrent)
    await cleanup_orphan_containers()
    console.print(f"[bold]Team runner[/bold] '{machine}' on the hub {hub}  (up to {budget.max_concurrent} containers)")

    async with httpx.AsyncClient() as client:
        stream_stop = asyncio.Event()
        streamer = asyncio.create_task(_stream_traces(client, hub, token, machine, stream_stop))
        try:
            await _claim_loop(settings, client, hub, token, machine, models, timeout_s, once)
        finally:
            stream_stop.set()
            await streamer


async def _claim_loop(settings, client, hub, token, machine, models, timeout_s, once) -> None:
    tried: set[str] = set()  # this runner won't re-take a challenge it already failed
    idle = 0
    while True:
        got = await _post(client, hub, "/team/claim", token, machine=machine)
        claim = got.get("challenge")
        name = claim and claim["name"]
        if claim and name in tried:
            # the hub handed back one this machine already tried; let another machine have it.
            await _post(client, hub, "/team/release", token, machine=machine, challenge=name)
            claim = None
        if not claim:
            if once:
                console.print("Nothing left for this machine. Done.")
                return
            idle += 1
            if idle == 1:
                console.print("Nothing to claim right now; waiting for the board to open up.")
            await asyncio.sleep(POLL_S)
            continue
        idle = 0
        tried.add(name)
        await _solve(settings, client, hub, token, machine, claim, models, timeout_s)


@click.command()
@click.option("--hub", required=True, help="The team hub URL, e.g. http://biriyani:9000")
@click.option("--name", "machine", default=None, help="This machine's name (default: hostname)")
@click.option("--models", multiple=True, help="Model specs (default: the standard lineup)")
@click.option("--platform", default="local", type=click.Choice(["ctfd", "htb", "web", "local"]), help="Where to pull/submit (default: local)")
@click.option("--site", default=None, help="A CTF site saved in ctf-dash (for ctfd)")
@click.option("--timeout", "timeout_s", default=1200, type=int, help="Seconds to spend per challenge before releasing it")
@click.option("--once", is_flag=True, help="Stop when the board has nothing left, instead of waiting")
def run(hub: str, machine: str | None, models: tuple[str, ...], platform: str, site: str | None, timeout_s: int, once: bool) -> None:
    """Join the team: take challenges from the hub and solve them."""
    logging.basicConfig(level=logging.WARNING)
    token = os.environ.get("CTF_TEAM_TOKEN", "")
    if not token:
        raise SystemExit("Set CTF_TEAM_TOKEN to the shared secret your hub uses.")
    settings = Settings()
    if site:
        from backend.sites import use_site
        use_site(settings, site)
    if platform:
        settings.platform = platform
    machine = machine or socket.gethostname()
    specs = list(models) if models else list(DEFAULT_MODELS)
    asyncio.run(_run(settings, hub, token, machine, specs, timeout_s, once))


if __name__ == "__main__":
    run()
