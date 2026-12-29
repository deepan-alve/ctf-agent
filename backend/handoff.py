"""What the next model needs to know when it takes over a challenge.

A model cannot read another model's conversation, so it gets the work itself: every
flag that was tried, what was said, and the commands with the start of their output.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.refusal import is_refusal
from backend.tracing import plain_result

NOTES_LIMIT = 24_000
RESULT_CHARS = 700
SAID_CHARS = 1_200
COMMAND_CHARS = 1_500


def read_events(path: str | Path) -> list[dict[str, Any]]:
    out = []
    try:
        lines = Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            out.append(event)
    return out


def _cut(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else f"{text[:limit]} [cut, {len(text)} characters]"


def _call(event: dict[str, Any]) -> str:
    raw = event.get("args")
    try:
        args = raw if isinstance(raw, dict) else json.loads(raw or "")
    except ValueError:
        args = {}
    text = args.get("command") if isinstance(args, dict) else None
    return _cut(text if isinstance(text, str) else f"{event.get('tool')} {raw}", COMMAND_CHARS)


def notes(events: list[dict[str, Any]], limit: int = NOTES_LIMIT) -> str:
    """The work so far, oldest first. When it is too long, the oldest steps go."""
    flags = list(dict.fromkeys(f"- {e.get('flag')}: {e.get('display') or e.get('verdict')}"
                               for e in events if e.get("type") == "submission" and e.get("flag")))
    steps: list[str] = []
    for e in events:
        kind = e.get("type")
        if kind == "tool_call":
            steps.append(f"$ {_call(e)}")
        elif kind == "tool_result":
            steps.append(_cut(plain_result(e.get("result")), RESULT_CHARS))
        elif kind == "model_response" and not is_refusal(str(e.get("text", "")), had_tool_calls=False):
            steps.append(f"Said: {_cut(str(e.get('text', '')), SAID_CHARS)}")
        elif kind == "said":
            steps.append(f"The operator wrote: {_cut(str(e.get('text', '')), SAID_CHARS)}")
    kept: list[str] = []
    size = 0
    for step in reversed([s for s in steps if s]):
        size += len(step) + 2
        if size > limit:
            kept.append("[earlier steps left out]")
            break
        kept.append(step)
    parts = []
    if flags:
        parts.append("Flags that were tried:\n" + "\n".join(flags[-20:]))
    if kept:
        parts.append("Steps, oldest first:\n" + "\n\n".join(reversed(kept)))
    return "\n\n".join(parts)


def brief(path: str | Path, *, same_container: bool) -> str:
    """The first message to the model that takes over."""
    work = notes(read_events(path))
    where = (
        "You are in the same container, so every file it made is still in /challenge/workspace."
        if same_container else
        "This container is new. Files the other model made are gone, so make again the ones you need."
    )
    if not work:
        return "Solve this CTF challenge."
    return (
        "Another model worked on this authorized CTF challenge before you. You take over now. "
        f"{where} Check its conclusions before you build on them, do not repeat what failed, and go on until "
        f"you have the flag.\n\n--- Its work ---\n{work}\n--- End of its work ---"
    )
