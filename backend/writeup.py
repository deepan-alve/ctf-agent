"""Per-solve writeup: a clean markdown record generated from the solver trace.

Written on FLAG_FOUND next to the knowledge-base record. Reuses the KB's trace
summarizer so the technique and command extraction stay consistent.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from backend.knowledge import summarize_trace


def _slug(s: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (s or "challenge").lower())
    return re.sub(r"-+", "-", s).strip("-") or "challenge"


def _read_events(log_path: str | None) -> list[dict[str, Any]]:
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
    return events


def write_solve(meta, result, out_root: str = "writeups") -> str:
    """Generate a markdown writeup for a solved challenge. Returns the path."""
    events = _read_events(getattr(result, "log_path", None))
    technique, commands = summarize_trace(events, getattr(result, "findings_summary", "") or "")

    out = Path(out_root)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{_slug(getattr(meta, 'name', 'challenge'))}-{time.strftime('%Y%m%d-%H%M%S')}.md"

    lines = [
        f"# {getattr(meta, 'name', 'challenge')}",
        "",
        f"- Category: {getattr(meta, 'category', '') or 'unknown'}",
        f"- Flag: `{getattr(result, 'flag', '')}`",
        f"- Cost: ${getattr(result, 'cost_usd', 0):.2f} over {getattr(result, 'step_count', 0)} steps",
        "",
        "## Approach",
        "",
        technique or "solved",
        "",
    ]
    if commands:
        lines += ["## Key commands", "", "```bash", *commands, "```", ""]

    key = [e for e in events if e.get("type") in ("tool_call", "flag_confirmed", "finish", "refusal_detected")]
    if key:
        lines += ["## Timeline", ""]
        for e in key[:40]:
            t = e.get("type")
            if t == "tool_call":
                a = e.get("args")
                try:
                    a = json.loads(a) if isinstance(a, str) else a
                except Exception:
                    a = {}
                detail = a.get("command", "") if isinstance(a, dict) else ""
                lines.append(f"- `{e.get('tool')}` {str(detail)[:100]}")
            elif t == "finish":
                lines.append(f"- done: {e.get('status')}")
            elif t == "flag_confirmed":
                lines.append("- flag confirmed")
            elif t == "refusal_detected":
                lines.append("- refusal detected (routed to uncensored fallback)")
        lines.append("")

    path.write_text("\n".join(lines))
    return str(path)
