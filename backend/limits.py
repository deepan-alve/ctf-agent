"""How much of the Claude and ChatGPT plans is used.

Both tools report it themselves. Codex answers a question that costs nothing. Claude
only says it along with a reply, so it comes from the running agents, or from one
tiny prompt when somebody asks for it.

A window is {"key": "5h" | "week" | ..., "name", "used": 0..1 or None, "resets": ts, "status"}.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

LIMITS_FILE = "limits.json"


_credit_cache: dict[str, Any] = {"at": 0.0, "data": None}


async def deepseek_credit(settings: Any) -> dict[str, Any] | None:
    """How much pay-per-token credit the DeepSeek (openuncensored) key has left.

    DeepSeek is the only model billed per token, so this is the one real balance to
    watch. None when no key is configured, so the dashboard just hides it.
    """
    key = getattr(settings, "deepseek_api_key", "") or ""
    base = (getattr(settings, "deepseek_base_url", "") or "").rstrip("/")
    if not key or not base:
        return None
    now = time.monotonic()
    if now - _credit_cache["at"] < 60 and _credit_cache["data"] is not None:
        return _credit_cache["data"]
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            r = await client.get(f"{base}/credits", headers={"Authorization": f"Bearer {key}"})
        d = (r.json() or {}).get("data", {}) if r.status_code == 200 else {}
    except Exception as e:
        logger.warning("DeepSeek credit check failed: %s", e)
        d = {}
    if not d:
        return _credit_cache["data"]  # keep the last good value on a blip
    out = {
        "remaining_usd": float(d.get("remaining_usd") or d.get("balance_usd") or 0),
        "balance_usd": float(d.get("balance_usd") or 0),
        "pending_usd": float(d.get("pending_usage_usd") or 0),
        "top_up_url": str(d.get("top_up_url") or ""),
    }
    _credit_cache.update(at=now, data=out)
    return out
CODEX_EVERY_S = 5 * 60
CLAUDE_NAMES = {"five_hour": ("5h", "5 hours"), "seven_day": ("week", "Week")}


def claude_windows(raw: dict[str, Any]) -> list[dict[str, Any]]:
    """Read the `rate_limit_info` of a Claude rate limit event."""
    seen = raw.get("unifiedWindows") or {}
    if not seen and raw.get("rateLimitType"):  # older versions name one window
        seen = {raw["rateLimitType"]: {"utilization": raw.get("utilization"), "resetsAt": raw.get("resetsAt"),
                                       "status": raw.get("status")}}
    out = []
    for key, w in seen.items():
        short, name = CLAUDE_NAMES.get(key, (key, key.replace("seven_day_", "Week, ").replace("_", " ").capitalize()))
        out.append({"key": short, "name": name, "used": w.get("utilization"), "resets": w.get("resetsAt"),
                    "status": w.get("status") or "allowed"})
    return sorted(out, key=lambda w: (w["key"] != "5h", w["key"] != "week", w["key"]))


def codex_windows(limits: dict[str, Any]) -> list[dict[str, Any]]:
    """Read a Codex `RateLimitSnapshot`."""
    out = []
    for w in (limits.get("primary"), limits.get("secondary")):
        if not w:
            continue
        minutes = w.get("windowDurationMins") or 0
        key, name = {300: ("5h", "5 hours"), 10080: ("week", "Week")}.get(
            minutes, (f"{minutes}m", f"{round(minutes / 1440)} days" if minutes >= 2880 else f"{round(minutes / 60)} hours"))
        used = (w.get("usedPercent") or 0) / 100
        out.append({"key": key, "name": name, "used": used, "resets": w.get("resetsAt"),
                    "status": "rejected" if used >= 1 else "allowed"})
    return out


async def ask_codex() -> dict[str, Any]:
    """Ask the Codex app server. Uses no tokens."""
    proc = await asyncio.create_subprocess_exec(
        "codex", "app-server", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, limit=2**22,
    )
    assert proc.stdin and proc.stdout

    async def call(msg: dict[str, Any]) -> dict[str, Any]:
        proc.stdin.write((json.dumps(msg) + "\n").encode())
        await proc.stdin.drain()
        while "id" in msg:
            line = await proc.stdout.readline()
            if not line:
                raise RuntimeError("Codex closed early")
            if (answer := json.loads(line)).get("id") == msg["id"]:
                return answer
        return {}

    try:
        async with asyncio.timeout(40):
            await call({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "ctf-agent", "version": "2.0.0"}}})
            await call({"method": "initialized", "params": {}})
            answer = await call({"id": 2, "method": "account/rateLimits/read"})
        limits = (answer.get("result") or {}).get("rateLimits")
        if not limits:
            raise RuntimeError("Codex is not signed in. Run: codex login")
        return {"windows": codex_windows(limits), "plan": str(limits.get("planType") or "")}
    finally:
        if proc.returncode is None:
            proc.kill()
        await proc.wait()


async def ask_claude() -> dict[str, Any]:
    """Send Haiku a two word prompt and read the limits that come with the reply."""
    from claude_agent_sdk import ClaudeAgentOptions, RateLimitEvent, query

    windows: list[dict[str, Any]] = []
    options = ClaudeAgentOptions(model="haiku", system_prompt="Reply ok.", tools=[], setting_sources=[], max_turns=1,
                                 env={"CLAUDECODE": ""})
    async with asyncio.timeout(60):
        async for message in query(prompt="Say ok", options=options):
            if isinstance(message, RateLimitEvent):
                windows = claude_windows(message.rate_limit_info.raw)
    if not windows:
        raise RuntimeError("Claude did not say. An API key has no plan limits.")
    return {"windows": windows, "plan": ""}


class Limits:
    """The last known limits of both plans, kept on disk so a restart does not forget them."""

    ask = {"claude": ask_claude, "openai": ask_codex}

    def __init__(self, logs: Path) -> None:
        self.path = logs / LIMITS_FILE
        self._busy: dict[str, asyncio.Task] = {}
        self._failed: dict[str, dict[str, Any]] = {}
        try:
            self._known: dict[str, dict[str, Any]] = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self._known = {}

    def refresh(self, maker: str) -> asyncio.Task:
        """Ask one maker now, once at a time."""
        if maker not in self._busy:
            task = asyncio.get_running_loop().create_task(self._refresh(maker))
            self._busy[maker] = task
            task.add_done_callback(lambda _: self._busy.pop(maker, None))
        return self._busy[maker]

    async def _refresh(self, maker: str) -> None:
        try:
            said = await self.ask[maker]()
        except Exception as e:
            why = {FileNotFoundError: "Codex is not installed.", TimeoutError: "It took too long to answer."}.get(type(e))
            self._failed[maker] = {"at": time.time(), "error": why or re.sub(r"\s+", " ", str(e))[:200] or type(e).__name__}
            logger.warning("Could not read the %s limits: %s", maker, e)
            return
        self._failed.pop(maker, None)
        self._known[maker] = {**said, "at": time.time()}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._known))
        except OSError:
            pass

    def read(self, heard: dict[str, dict[str, Any]], *, ask: bool = True) -> list[dict[str, Any]]:
        """Both plans. `heard` is what the agents reported in their traces."""
        now, out = time.time(), []
        for maker in ("claude", "openai"):
            best = max((x for x in (self._known.get(maker), heard.get(maker)) if x), key=lambda x: x["at"], default=None)
            failed = self._failed.get(maker)
            last_try = max((best or {}).get("at", 0), (failed or {}).get("at", 0))
            if ask and maker == "openai" and now - last_try > CODEX_EVERY_S:
                self.refresh(maker)
            windows = [
                # A window that has reset since then is empty again.
                {**w, "used": 0.0, "resets": None, "status": "allowed"} if w.get("resets") and w["resets"] < now else w
                for w in (best or {}).get("windows", [])
            ]
            out.append({"maker": maker, "at": (best or {}).get("at"), "plan": (best or {}).get("plan", ""),
                        "windows": windows, "asking": maker in self._busy,
                        "error": failed["error"] if failed and failed["at"] > (best or {}).get("at", 0) else None})
        return out
