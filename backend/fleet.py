"""Read model for the dashboard: who is working, on what, and what they found.

Built only from files on disk, so it works during a run, after it, and from a
separate process:

  logs/trace-*.jsonl      one per solver (backend/tracing.py)
  logs/coordinator.jsonl  spawns, kills, broadcasts, coordinator submissions
  logs/board.json         the competition's challenge list
  challenges/*/metadata.yml, writeups/*.md
  challenges/<site>/*/metadata.yml, for a site added in the dashboard

Traces are tailed, not re-read: a poll parses only the bytes added since the last.
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from backend.models import effort_from_spec, model_id_from_spec, provider_from_spec
from backend.tracing import BOARD_FILE, COORDINATOR_LOG, process_alive, verdict_of

# A trace from before schema 2 names no process. Silence this long means it is gone:
# the longest normal pause is a 5 minute cooldown.
SILENT_AFTER_S = 15 * 60
ACTIVITY_WINDOW_S = 10 * 60
ACTIVITY_BINS = 60
LANE_BINS = 120
PACE_BINS = 72
FEED_LIMIT = 80
LIVE_STEPS = 6     # what one tile of the live view can show
LIVE_ENDED = 12    # runs shown there when nobody is working
LIVE_TEXT = 900

ACTIVE = ("starting", "working", "waiting", "paused")

# When one agent tries the same flag twice, the more telling verdict is kept.
VERDICT_RANK = ("accepted", "rejected", "unverified", "dry_run", "late", "duplicate", "held", "error")
FOUND_VERDICTS = ("accepted", "unverified", "dry_run")

_SUBMIT_CMD = re.compile(r"submit_flag\s+['\"]?(.+?)['\"]?\s*$")


# --------------------------------------------------------------------- names


def model_label(spec: str) -> str:
    """'claude-sdk/claude-opus-4-6/max' -> 'Opus 4.6'."""
    raw = model_id_from_spec(spec)
    if m := re.search(r"claude-(\w+)-(\d+)(?:-(\d+))?", raw):
        name, major, minor = m.groups()
        return f"{name.capitalize()} {major}" + (f".{minor}" if minor else "")
    if raw.startswith("gpt-"):
        version, *rest = raw[4:].split("-")
        return " ".join([f"GPT-{version}", *(w.capitalize() if w == "codex" else w for w in rest)])
    brands = {"deepseek": "DeepSeek", "gemini": "Gemini"}
    return " ".join(brands.get(w, w.capitalize() if w.isalpha() else w) for w in raw.split("-"))


def brand_of(spec: str) -> str:
    raw = spec.lower()
    for needle, brand in (("claude", "claude"), ("gpt", "openai"), ("codex", "openai"),
                          ("deepseek", "deepseek"), ("gemini", "gemini")):
        if needle in raw:
            return brand
    return "other"


def _parse_args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def describe_call(tool: str, raw: Any) -> str:
    """One line saying what a tool call does, in the terms the tool uses."""
    args = _parse_args(raw)
    for key in ("command", "url", "path", "filename", "flag", "message", "query"):
        if isinstance(args.get(key), str) and args[key].strip():
            return " ".join(args[key].split())[:300]
    if tool == "StructuredOutput":
        return " ".join(str(args.get("method") or "final answer").split())[:300]
    return ""


# ------------------------------------------------------------------- tailing


@dataclass
class Tail:
    """Incremental reader for an append-only JSONL file."""

    path: Path
    events: list[dict[str, Any]] = field(default_factory=list)
    offset: int = 0
    _rest: bytes = b""

    def refresh(self) -> bool:
        """Read what was added. Returns True if anything changed."""
        try:
            size = self.path.stat().st_size
        except OSError:
            return False
        reset = size < self.offset
        if reset:
            self.events, self.offset, self._rest = [], 0, b""
        if size == self.offset:
            return reset
        with open(self.path, "rb") as fh:
            fh.seek(self.offset)
            chunk = fh.read()
        self.offset += len(chunk)
        *lines, self._rest = (self._rest + chunk).split(b"\n")
        for line in lines:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                self.events.append(event)
        return True


# -------------------------------------------------------------------- agents


def _legacy_submissions(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Schema 1 has no submission event. Pair each submit call with its result."""
    out: list[dict[str, Any]] = []
    pending: tuple[str, int, float] | None = None
    for e in events:
        kind = e.get("type")
        if kind == "tool_call":
            args = _parse_args(e.get("args"))
            flag = ""
            if e.get("tool") == "submit_flag":
                flag = str(args.get("flag", ""))
            elif m := _SUBMIT_CMD.search(str(args.get("command", "")).strip()):
                flag = m.group(1)
            pending = (flag.strip(), e.get("step", 0), e.get("ts", 0.0)) if flag else pending
        elif kind == "tool_result" and pending and e.get("step") == pending[1]:
            text = str(e.get("result", ""))
            if m := re.search(r"(DRY RUN|ALREADY SOLVED|INCORRECT|CORRECT|COOLDOWN|UNVERIFIED).*", text):
                out.append({"type": "submission", "ts": pending[2], "flag": pending[0],
                            "verdict": verdict_of(m.group(0)), "display": m.group(0)[:300]})
            pending = None
    return out


def _cost(events: list[dict[str, Any]], legacy_claude: bool) -> float:
    if legacy_claude:
        # `usage` holds the SDK's own running total, so it is right in every version.
        if told := [float(e["cost_usd"]) for e in events
                    if e.get("type") == "usage" and isinstance(e.get("cost_usd"), (int, float))]:
            return told[-1]
        # Before `usage` existed, each turn added that running total to itself, so
        # the last step between two turns is the real total.
        turns = [float(e["cost"]) for e in events
                 if e.get("type") == "turn_complete" and isinstance(e.get("cost"), (int, float))]
        if len(turns) > 1:
            return turns[-1] - turns[-2]
    costs = [float(e["cost_usd"]) for e in events if isinstance(e.get("cost_usd"), (int, float))]
    return max(costs, default=0.0)


def _tokens(events: list[dict[str, Any]], spec: str) -> tuple[int, int, int]:
    """(in, out, how much of `in` was cached). Each backend reports usage its own way."""
    usage = [e for e in events if e.get("type") == "usage"]
    if spec.startswith("codex/"):
        usage = usage[-1:]  # running totals
    # Anthropic leaves cache reads out of input_tokens. The others include them.
    # (A schema 1 trace names the bare model: "claude-opus-4-6".)
    cached = sum(int(e.get("cache_read_tokens") or 0) for e in usage)
    fresh = sum(int(e.get("input_tokens") or 0) for e in usage)
    return (
        fresh + cached if spec.startswith("claude") else fresh,
        sum(int(e.get("output_tokens") or 0) for e in usage),
        cached,
    )


def _status(events: list[dict[str, Any]], proc: str, last_ts: float, now: float) -> str:
    ended = False
    outcome = ""
    handed = False
    started = False
    resumed = True
    paused = False
    for e in events:
        kind = e.get("type")
        if kind == "start":
            started = True
        elif kind == "finish":
            outcome, resumed = str(e.get("status", "")), False
        elif kind == "handoff":
            handed = True
        elif kind == "paused":
            paused = True
        elif kind in ("bump", "tool_call", "resumed", "heard"):
            resumed, paused = True, False
        elif kind == "stop":
            ended = True

    if outcome == "flag_found":
        return "found"
    if handed:
        return "handed_over"
    if ended:
        if outcome == "gave_up":
            return "gave_up"
        return "failed" if outcome in ("error", "quota_error") else "stopped"
    gone = not process_alive(proc) if proc else now - last_ts > SILENT_AFTER_S
    if gone:
        return "lost"
    if not started:
        return "starting"
    if paused:
        return "paused"
    return "working" if resumed else "waiting"


def _last_calls(events: list[dict[str, Any]], count: int = 8) -> list[dict[str, Any]]:
    """The newest tool calls first, each as one line."""
    calls = [e for e in events if e.get("type") == "tool_call"][-count:]
    return [{"ts": e.get("ts"), "step": e.get("step"),
             "text": describe_call(str(e.get("tool", "")), e.get("args")) or str(e.get("tool", ""))}
            for e in reversed(calls)]


def _bins(times: list[float], start: float, end: float, count: int) -> list[int]:
    out = [0] * count
    span = max(end - start, 1e-6)
    for t in times:
        if start <= t <= end:
            out[min(count - 1, int((t - start) / span * count))] += 1
    return out


def read_agent(agent_id: str, events: list[dict[str, Any]], now: float) -> dict[str, Any] | None:
    """Reduce one trace to what the dashboard shows about that agent."""
    if not events:
        return None
    head = next((e for e in events if e.get("type") == "open"), {})
    start = next((e for e in events if e.get("type") == "start"), {})
    swarm = next((e for e in events if e.get("type") == "swarm"), {})
    spec = str(head.get("spec") or start.get("model") or "")
    legacy = "v" not in head

    first_ts = float(events[0].get("ts") or 0.0)
    last_ts = max((float(e["ts"]) for e in events if isinstance(e.get("ts"), (int, float))), default=first_ts)
    status = _status(events, str(head.get("proc", "")), last_ts, now)

    calls = [e for e in events if e.get("type") == "tool_call"]
    last_call = calls[-1] if calls else None
    doing: dict[str, Any] | None = None
    if last_call:
        latest = next(e for e in reversed(events) if e.get("type") in ("tool_call", "tool_result"))
        returned = latest.get("type") == "tool_result"
        doing = {
            "tool": str(last_call.get("tool", "")),
            "text": describe_call(str(last_call.get("tool", "")), last_call.get("args")),
            "since": last_ts if returned else last_call.get("ts", last_ts),
            "running": not returned,
        }

    subs = [e for e in events if e.get("type") == "submission"]
    if legacy:
        subs = _legacy_submissions(events)
        if not subs:
            subs = [{**e, "verdict": "unverified", "display": ""} for e in events
                    if e.get("type") == "flag_confirmed" and e.get("flag")]

    tokens_in, tokens_out, tokens_cached = _tokens(events, spec)
    box = next((e for e in reversed(events) if e.get("type") == "sandbox"), {})
    wait = next((e for e in reversed(events) if e.get("type") == "wait"), None)
    handoff = next((e for e in events if e.get("type") == "handoff"), None)
    error = next((e for e in reversed(events) if e.get("type") in ("error", "turn_failed")), None)
    active = status in ACTIVE
    end_ts = now if active else last_ts

    return {
        "id": agent_id,
        "challenge": str(head.get("challenge") or start.get("challenge") or agent_id),
        "category": str(start.get("category") or ""),
        "value": int(start.get("value") or 0),
        "swarm": str(swarm.get("id") or agent_id),
        "spec": spec,
        "label": model_label(spec) if spec else "Unknown model",
        "effort": effort_from_spec(spec),
        "provider": provider_from_spec(spec) if "/" in spec else "",
        "brand": brand_of(spec),
        "takes_over": str(swarm.get("takes_over") or ""),
        "continues": str(swarm.get("continues") or "") or None,
        "machine": str(head.get("machine", "")),  # set when streamed to the team hub
        "proc": str(head.get("proc", "")),
        "can_control": status in ACTIVE and bool(head.get("proc")) and process_alive(str(head.get("proc", ""))),
        "status": status,
        "started": first_ts,
        "ended": None if active else last_ts,
        "last": last_ts,
        "elapsed": max(0.0, end_ts - first_ts),
        "steps": max((e["step"] for e in calls if isinstance(e.get("step"), int)), default=0),
        "tries": 1 + sum(1 for e in events if e.get("type") == "bump"),
        "cost": round(_cost(events, legacy and brand_of(spec) == "claude"), 4),
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "tokens_cached": tokens_cached,
        "container": str(box.get("container") or "") or None,
        "has_tokens": any(e.get("type") == "usage" for e in events),
        "doing": doing,
        "wait_until": wait.get("until") if wait and status == "waiting" else None,
        "handed_to": model_label(str(handoff.get("to", ""))) if handoff else None,
        "handed_why": handoff.get("reason") if handoff else None,
        "error": str((error or {}).get("error", ""))[:300] or None,
        "activity": _bins([float(e.get("ts") or 0) for e in calls], now - ACTIVITY_WINDOW_S, now, ACTIVITY_BINS)
        if active else None,
        "_submissions": subs,
        "_limit": next((e for e in reversed(events) if e.get("type") == "limit"), None),
        "_note": max(((float(e.get("ts") or 0), str(e.get("text", ""))[:300]) for e in events
                      if e.get("type") == "finding" and e.get("text")), default=None),
    }


def read_flags(agent: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per flag an agent found, with the most telling verdict it got."""
    rows: dict[str, dict[str, Any]] = {}
    for s in agent["_submissions"]:
        flag, verdict = str(s.get("flag", "")), str(s.get("verdict", "error"))
        if not flag:
            continue
        row = rows.get(flag)
        if row is None:
            row = rows[flag] = {
                "flag": flag, "agent": agent["id"], "challenge": agent["challenge"],
                "label": agent["label"], "effort": agent["effort"], "brand": agent["brand"],
                "found": s.get("ts"), "took": max(0.0, float(s.get("ts") or 0) - agent["started"]),
                "verdict": verdict, "said": s.get("display", ""), "answered": s.get("ts"),
            }
        elif VERDICT_RANK.index(verdict) < VERDICT_RANK.index(row["verdict"]):
            row.update(verdict=verdict, said=s.get("display", ""), answered=s.get("ts"))
    return list(rows.values())


def merge_flags(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per flag. The credit goes to the run with the best verdict, then the earliest."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault((row["challenge"], row["flag"]), []).append(row)
    out = []
    for group in groups.values():
        best = min(group, key=lambda r: (VERDICT_RANK.index(r["verdict"]), r["found"] or 0))
        out.append({**best, "agents": [r["agent"] for r in group if r["agent"]]})
    out.sort(key=lambda r: r["found"] or 0, reverse=True)
    return out


# --------------------------------------------------------------------- fleet


class Fleet:
    def __init__(self, logs: Path, challenges: Path, writeups: Path,
                 solved_on: Callable[[], dict[str, set[str]]] = dict) -> None:
        """`solved_on` gives, per site folder, the challenges that site says are solved."""
        self.logs, self.challenges, self.writeups, self.solved_on = logs, challenges, writeups, solved_on
        self._tails: dict[str, Tail] = {}
        self._ended: dict[str, tuple[int, dict[str, Any]]] = {}

    # -- sources

    def _refresh(self) -> dict[str, Tail]:
        paths = {p.stem: p for p in self.logs.glob("trace-*.jsonl")} if self.logs.exists() else {}
        for gone in self._tails.keys() - paths.keys():
            del self._tails[gone]
        for stem, path in paths.items():
            self._tails.setdefault(stem, Tail(path)).refresh()
        return self._tails

    def _board(self) -> dict[str, dict[str, Any]]:
        """Every known challenge: the competition's list plus local folders."""
        out: dict[str, dict[str, Any]] = {}
        if self.challenges.exists():
            solved_on = self.solved_on()
            for meta in sorted([*self.challenges.glob("*/metadata.yml"), *self.challenges.glob("*/*/metadata.yml")]):
                above = meta.parent.parent
                site = above.name if above != self.challenges else ""
                if site and (above / "metadata.yml").exists():
                    continue  # a file inside a challenge, not a challenge
                try:
                    data = yaml.safe_load(meta.read_text()) or {}
                except (OSError, yaml.YAMLError):
                    continue
                if name := data.get("name"):
                    out[str(name)] = {
                        "category": str(data.get("category") or ""), "value": int(data.get("value") or 0),
                        "about": " ".join(str(data.get("description") or "").split()),
                        "solved": str(name) in solved_on.get(site, ()), "site": site, "folder": str(meta.parent),
                        # which CTF this challenge belongs to: a metadata field, else its folder, else Local.
                        "competition": str(data.get("competition") or data.get("event") or site or "Local"),
                    }
        board_site = self._last_board().get("site") or ""
        for c in self._last_board().get("challenges", []):
            row = out.setdefault(str(c["name"]), {"about": ""})
            row.update(category=c.get("category") or row.get("category", ""),
                       value=c.get("value") or row.get("value", 0), solved=bool(c.get("solved")))
            row.setdefault("competition", board_site or "Local")
        return out

    def _last_board(self) -> dict[str, Any]:
        """What the last coordinator run saw on its site."""
        try:
            return json.loads((self.logs / BOARD_FILE).read_text())
        except (OSError, ValueError):
            return {}

    def _coordinator(self) -> list[dict[str, Any]]:
        tail = Tail(self.logs / COORDINATOR_LOG)
        tail.refresh()
        return tail.events

    # -- views

    def agents(self, now: float) -> list[dict[str, Any]]:
        rows = []
        for stem, tail in self._refresh().items():
            size, row = self._ended.get(stem, (-1, None))
            if size != tail.offset:
                row = read_agent(stem, tail.events, now)
                if row and row["status"] not in ACTIVE:  # it will not change by itself any more
                    self._ended[stem] = (tail.offset, row)
            if row:
                rows.append({**row})
        rows.sort(key=lambda a: a["started"], reverse=True)
        return rows

    def state(self, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        agents = self.agents(now)
        board = self._board()
        coordinator = self._coordinator()

        flags = [f for a in agents for f in read_flags(a)]
        for e in coordinator:
            if e.get("type") == "submission" and e.get("flag"):
                flags.append({
                    "flag": e["flag"], "agent": None, "challenge": e.get("challenge", ""),
                    "label": "Coordinator", "effort": None, "brand": "coordinator",
                    "found": e.get("ts"), "took": None, "verdict": e.get("verdict", "error"),
                    "said": e.get("display", ""), "answered": e.get("ts"),
                })
        flags.sort(key=lambda f: f["found"] or 0, reverse=True)

        challenges = self._challenges(board, agents, flags)
        by_name = {c["name"]: c for c in challenges}
        for row in (*agents, *flags):
            known = by_name.get(row["challenge"])
            row["category"] = known["category"] if known else row.get("category", "")
            row["value"] = known["value"] if known else row.get("value", 0)
            row["competition"] = known["competition"] if known else row.get("competition", "Local")

        solved = [c for c in challenges if c["state"] == "accepted"]
        shown = merge_flags(flags)
        verdicts = Counter(f["verdict"] for f in shown)
        feed = self._feed(agents, flags, coordinator)
        for a in agents:
            del a["_submissions"], a["_note"], a["_limit"]
        return {
            "now": now,
            "totals": {
                "challenges": len(challenges),
                "solved": len(solved),
                "found": sum(1 for c in challenges if c["state"] == "found"),
                "left": len(challenges) - len(solved),
                "points": sum(c["value"] for c in solved),
                "points_total": sum(c["value"] for c in challenges),
                "agents": len(agents),
                "working": sum(1 for a in agents if a["status"] in ("working", "starting")),
                "waiting": sum(1 for a in agents if a["status"] == "waiting"),
                "done": sum(1 for a in agents if a["status"] not in ACTIVE),
                "flags_found": len(shown),
                "flags_sent": verdicts["accepted"] + verdicts["rejected"],
                "flags_accepted": verdicts["accepted"],
                "flags_rejected": verdicts["rejected"],
                "cost": round(sum(a["cost"] for a in agents), 4),
                "tokens_in": sum(a["tokens_in"] for a in agents),
                "tokens_out": sum(a["tokens_out"] for a in agents),
                "tokens_cached": sum(a["tokens_cached"] for a in agents),
                "tokens_known": sum(1 for a in agents if a["has_tokens"]),
            },
            "challenges": challenges,
            "agents": agents,
            "flags": shown,
            "models": self._models(agents, flags),
            "feed": feed,
            "pace": self._pace(agents),
            "site": self._last_board().get("site") or None,
            "writeups": len(list(self.writeups.glob("*.md"))) if self.writeups.exists() else 0,
        }

    @staticmethod
    def _challenges(board, agents, flags) -> list[dict[str, Any]]:
        names = dict.fromkeys([*board, *(a["challenge"] for a in agents)])
        out = []
        for name in names:
            info = board.get(name, {})
            mine = [a for a in agents if a["challenge"] == name]
            got = [f for f in flags if f["challenge"] == name]
            best = next((f for v in FOUND_VERDICTS for f in reversed(got) if f["verdict"] == v), None)
            active = [a for a in mine if a["status"] in ACTIVE]
            if info.get("solved") or (best and best["verdict"] == "accepted"):
                state = "accepted"
            elif best:
                state = "found"
            elif active:
                state = "working"
            else:
                state = "stopped" if mine else "idle"
            out.append({
                "name": name,
                "category": info.get("category") or next((a["category"] for a in mine if a["category"]), ""),
                "value": info.get("value") or next((a["value"] for a in mine if a["value"]), 0),
                "about": info.get("about", ""),
                "site": info.get("site", ""),
                "competition": info.get("competition") or "Local",
                "folder": info.get("folder", ""),
                "state": state,
                "agents": len(mine),
                "active": len(active),
                "cost": round(sum(a["cost"] for a in mine), 4),
                "steps": sum(a["steps"] for a in mine),
                "last": max((a["last"] for a in mine), default=None),
                "flag": best["flag"] if best else None,
                "lead": max((a["_note"] for a in mine if a["_note"]), default=(0, ""))[1],
                "solver": {k: best[k] for k in ("label", "effort", "brand", "agent", "took", "found")}
                if best else None,
            })
        out.sort(key=lambda c: (c["category"].lower(), c["value"], c["name"].lower()))
        return out

    @staticmethod
    def _models(agents, flags) -> list[dict[str, Any]]:
        """How each model at each effort level is doing across every challenge."""
        rows: dict[str, dict[str, Any]] = {}
        for a in agents:
            r = rows.setdefault(a["spec"], {
                "spec": a["spec"], "label": a["label"], "effort": a["effort"], "brand": a["brand"],
                "provider": a["provider"], "runs": 0, "active": 0, "challenges": set(), "won": set(),
                "steps": 0, "cost": 0.0, "tokens": 0, "tokens_out": 0, "tokens_cached": 0, "took": [],
            })
            r["runs"] += 1
            r["active"] += a["status"] in ACTIVE
            r["challenges"].add(a["challenge"])
            r["steps"] += a["steps"]
            r["cost"] += a["cost"]
            r["tokens"] += a["tokens_in"] + a["tokens_out"]
            r["tokens_out"] += a["tokens_out"]
            r["tokens_cached"] += a["tokens_cached"]
            for f in flags:
                if f["agent"] == a["id"] and f["verdict"] in FOUND_VERDICTS:
                    r["won"].add(a["challenge"])
                    r["took"].append(f["took"])
        out = []
        for r in rows.values():
            took = sorted(r.pop("took"))
            out.append({**r, "challenges": len(r["challenges"]), "won": len(r["won"]),
                        "cost": round(r["cost"], 4), "median_took": took[len(took) // 2] if took else None})
        out.sort(key=lambda r: (-r["won"], -r["active"], r["label"], r["effort"] or ""))
        return out

    def _pace(self, agents) -> dict[str, Any] | None:
        """Steps taken by everyone, from the first run to the last event."""
        if not agents:
            return None
        start, end = min(a["started"] for a in agents), max(a["last"] for a in agents)
        times = [e["ts"] for a in agents for e in self._tails[a["id"]].events if e.get("type") == "tool_call"]
        return {"start": start, "end": end, "bins": _bins(times, start, end, PACE_BINS)}

    def _feed(self, agents, flags, coordinator) -> list[dict[str, Any]]:
        """What happened, newest first. Tool calls stay in the trace."""
        out: list[dict[str, Any]] = []
        for a in agents:
            who = {"label": a["label"], "effort": a["effort"], "brand": a["brand"],
                   "agent": a["id"], "challenge": a["challenge"]}
            for e in self._tails[a["id"]].events:
                kind, ts = e.get("type"), e.get("ts")
                if kind == "finding":
                    out.append({**who, "ts": ts, "kind": "finding", "text": str(e.get("text", ""))[:300]})
                elif kind == "handoff":
                    out.append({**who, "ts": ts, "kind": "handoff",
                                "text": model_label(str(e.get("to", ""))), "why": e.get("reason")})
                elif kind == "start":
                    out.append({**who, "ts": ts, "kind": "start", "text": ""})
                elif kind in ("error", "turn_failed"):
                    out.append({**who, "ts": ts, "kind": "error", "text": str(e.get("error", ""))[:300]})
        out += [{"label": f["label"], "effort": f["effort"], "brand": f["brand"], "agent": f["agent"],
                 "challenge": f["challenge"], "ts": f["answered"], "kind": "flag",
                 "text": f["flag"], "verdict": f["verdict"]} for f in flags]
        out += [{"label": "Coordinator", "effort": None, "brand": "coordinator", "agent": None,
                 "challenge": e.get("challenge", ""), "ts": e.get("ts"), "kind": e["type"],
                 "text": str(e.get("text", "") or e.get("agents", ""))[:300]}
                for e in coordinator if e.get("type") in ("spawn", "kill", "broadcast")]
        out.sort(key=lambda e: e["ts"] or 0, reverse=True)
        return out[:FEED_LIMIT]

    def lanes(self, challenge: str, now: float | None = None) -> dict[str, Any]:
        """Every agent on one challenge against a shared clock, newest round first."""
        now = time.time() if now is None else now
        rounds: dict[str, list[dict[str, Any]]] = {}
        for a in self.agents(now):
            if a["challenge"] == challenge:
                rounds.setdefault(a["swarm"], []).append(a)
        out = []
        for swarm, members in rounds.items():
            start = min(a["started"] for a in members)
            end = max((now if a["status"] in ACTIVE else a["last"]) for a in members)
            span = max(end - start, 1.0)
            lanes = []
            for a in sorted(members, key=lambda a: a["started"]):
                events = self._tails[a["id"]].events
                calls = [float(e.get("ts") or 0) for e in events if e.get("type") == "tool_call"]
                marks = [{"at": round((float(e.get("ts") or start) - start) / span, 4), "kind": e["type"],
                          "ts": e.get("ts"), "text": str(e.get("text") or e.get("to") or e.get("error") or "")[:300]}
                         for e in events if e.get("type") in ("finding", "handoff", "error", "wait")]
                marks += [{"at": round((float(f["found"] or start) - start) / span, 4), "kind": "flag",
                           "ts": f["found"], "text": f["flag"], "verdict": f["verdict"]} for f in read_flags(a)]
                lanes.append({
                    "agent": a["id"], "from": round((a["started"] - start) / span, 4),
                    "to": round(((now if a["status"] in ACTIVE else a["last"]) - start) / span, 4),
                    "bins": _bins(calls, start, end, LANE_BINS), "marks": marks,
                    "tail": _last_calls(events),
                })
            out.append({"swarm": swarm, "start": start, "end": end, "lanes": lanes})
        out.sort(key=lambda r: r["start"], reverse=True)
        return {"challenge": challenge, "rounds": out}

    def live(self, now: float | None = None) -> dict[str, Any]:
        """The end of each running trace, enough to fill one tile per agent."""
        now = time.time() if now is None else now
        agents = self.agents(now)
        shown = [a for a in agents if a["status"] in ACTIVE] or agents[:LIVE_ENDED]
        out = []
        for a in shown:
            events = self._tails[a["id"]].events
            calls = [i for i, e in enumerate(events) if e.get("type") == "tool_call"]
            first = calls[-LIVE_STEPS] if len(calls) >= LIVE_STEPS else 0
            out.append({"id": a["id"], "events": [
                {**e, **{k: e[k][:LIVE_TEXT] for k in ("result", "text", "args", "insights") if isinstance(e.get(k), str)}}
                for e in events[first:] if e.get("type") not in ("open", "swarm", "usage", "sandbox", "limit")
            ]})
        return {"agents": out}

    def limits(self) -> dict[str, dict[str, Any]]:
        """The newest plan limits any agent reported, per maker."""
        out: dict[str, dict[str, Any]] = {}
        for a in self.agents(time.time()):
            e = a["_limit"]
            if e and e["ts"] > out.get(e["maker"], {}).get("at", 0):
                out[e["maker"]] = {"at": e["ts"], "plan": e.get("plan", ""), "windows": e["windows"]}
        return out

    def trace(self, agent_id: str, after: int = 0) -> dict[str, Any] | None:
        tail = self._refresh().get(agent_id)
        if tail is None:
            return None
        return {"id": agent_id, "total": len(tail.events), "events": tail.events[max(0, after):]}

    def control_proc(self, agent_id: str) -> str:
        """The process stamp that runs this agent, so the dashboard can reach its control line."""
        tail = self._refresh().get(agent_id)
        if tail is None:
            return ""
        head = next((e for e in tail.events if e.get("type") == "open"), {})
        return str(head.get("proc", ""))

    # -- writeups

    def writeup_list(self) -> list[dict[str, Any]]:
        if not self.writeups.exists():
            return []
        out = []
        for path in sorted(self.writeups.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True):
            text = path.read_text(errors="replace")
            title = re.search(r"^# (.+)$", text, re.M)
            category = re.search(r"^- Category: (.+)$", text, re.M)
            approach = re.search(r"^## Approach\s+(.+)$", text, re.M)
            out.append({"name": path.stem, "title": title.group(1) if title else path.stem,
                        "category": category.group(1).strip() if category else "",
                        "approach": approach.group(1).strip()[:200] if approach else "",
                        "ts": path.stat().st_mtime})
        return out

    def writeup(self, name: str) -> str | None:
        path = self.writeups / f"{name}.md"
        if path.parent != self.writeups or not path.is_file():
            return None
        return path.read_text(errors="replace")
