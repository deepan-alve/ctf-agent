"""SQLite knowledge base.

Remembers how past challenges were solved (a short technique plus the commands
that worked) and feeds relevant prior solves back into the solver prompt, so
later challenges benefit from earlier ones. Same-category solves are preferred;
the current challenge is never fed back to itself (no flag leak).

Env: CTF_KB_PATH (default knowledge.db).
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS solves (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  challenge TEXT NOT NULL,
  category TEXT,
  model TEXT,
  flag TEXT,
  technique TEXT,
  commands TEXT,          -- JSON list of shell commands
  created_at REAL
);
CREATE INDEX IF NOT EXISTS idx_solves_category ON solves(category);
"""


def _db_path(path: str | None = None) -> str:
    return path or os.environ.get("CTF_KB_PATH", "knowledge.db")


def _conn(path: str | None = None) -> sqlite3.Connection:
    c = sqlite3.connect(_db_path(path))
    c.row_factory = sqlite3.Row
    c.executescript(_SCHEMA)
    return c


def _parse_args(args: Any) -> dict[str, Any]:
    if isinstance(args, dict):
        return args
    if isinstance(args, str):
        try:
            d = json.loads(args)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}
    return {}


def summarize_trace(events: list[dict[str, Any]], findings: str = "") -> tuple[str, list[str]]:
    """Extract (technique, commands) from a solver's trace events."""
    commands: list[str] = []
    technique = ""
    for e in events:
        t = e.get("type")
        if t == "tool_call" and e.get("tool") == "Bash":
            cmd = _parse_args(e.get("args")).get("command")
            if isinstance(cmd, str) and cmd.strip():
                commands.append(cmd.strip())
        elif t == "tool_call" and e.get("tool") == "StructuredOutput":
            m = _parse_args(e.get("args")).get("method")
            if isinstance(m, str) and m.strip():
                technique = m.strip()
    if not technique:
        technique = (findings or "").strip()[:240] or "solved"
    # dedupe commands, keep order, cap
    seen: set[str] = set()
    uniq = [c for c in commands if not (c in seen or seen.add(c))]
    return technique[:240], uniq[:20]


def record_solve(
    challenge: str,
    category: str,
    model: str,
    flag: str | None,
    technique: str,
    commands: list[str],
    path: str | None = None,
) -> None:
    try:
        with _conn(path) as c:
            c.execute(
                "INSERT INTO solves (challenge, category, model, flag, technique, commands, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (challenge, category or "", model or "", flag or "",
                 technique or "", json.dumps(commands or []), time.time()),
            )
    except Exception as e:
        logger.warning("KB record_solve failed: %s", e)


def record_solve_from_trace(
    challenge: str,
    category: str,
    model: str,
    flag: str | None,
    log_path: str | None,
    findings: str = "",
    path: str | None = None,
) -> None:
    """Parse a solver's JSONL trace and record the solve."""
    events: list[dict[str, Any]] = []
    if log_path and Path(log_path).exists():
        try:
            for line in Path(log_path).read_text(errors="replace").splitlines():
                line = line.strip()
                if line:
                    try:
                        events.append(json.loads(line))
                    except Exception:
                        continue
        except Exception:
            pass
    technique, commands = summarize_trace(events, findings)
    record_solve(challenge, category, model, flag, technique, commands, path)


def retrieve(category: str, challenge: str, limit: int = 3, path: str | None = None) -> list[dict[str, Any]]:
    """Relevant past solves: same category first, most recent, one per challenge,
    excluding the current challenge."""
    try:
        with _conn(path) as c:
            rows = c.execute(
                "SELECT challenge, category, model, flag, technique, commands, MAX(created_at) AS ts "
                "FROM solves WHERE challenge != ? GROUP BY challenge "
                "ORDER BY (category = ?) DESC, ts DESC LIMIT ?",
                (challenge, category or "", limit),
            ).fetchall()
    except Exception as e:
        logger.warning("KB retrieve failed: %s", e)
        return []
    out: list[dict[str, Any]] = []
    for r in rows:
        try:
            cmds = json.loads(r["commands"] or "[]")
        except Exception:
            cmds = []
        out.append({
            "challenge": r["challenge"], "category": r["category"],
            "technique": r["technique"], "commands": cmds,
        })
    return out


def kb_block(category: str, challenge: str, path: str | None = None) -> list[str]:
    """Prompt lines injecting relevant prior solves; empty when the KB has none."""
    rows = retrieve(category, challenge, path=path)
    if not rows:
        return []
    lines = ["## Prior solves (knowledge base)", "",
             "Techniques that worked on earlier challenges. Use as leads, verify before trusting:"]
    for r in rows:
        cat = f"[{r['category']}] " if r["category"] else ""
        lines.append(f"- {cat}{r['challenge']}: {r['technique']}")
        for cmd in r["commands"][:3]:
            lines.append(f"    $ {cmd}")
    lines.append("")
    return lines
