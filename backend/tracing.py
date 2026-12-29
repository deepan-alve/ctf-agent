"""JSONL event tracing: one file per solver, streamable via tail -f.

Each trace stands on its own. The dashboard (backend/fleet.py) rebuilds who is
working, on what, and what was found from these files alone, so everything it
needs to say must be written here.

Schema 2 (field `v` on the `open` event) added: open, swarm, submission, wait,
handoff, finding, and a `cost_usd` that is a true running total. Later additions,
absent from older traces: sandbox (the container an agent works in) and limit (how
much of a subscription is used).
"""

from __future__ import annotations

import atexit
import json
import os
import time
from pathlib import Path
from typing import Any

SCHEMA = 2
COORDINATOR_LOG = "coordinator.jsonl"
BOARD_FILE = "board.json"

# How much of each kind of text a trace keeps. Enough to follow the work on the
# harness page, not so much that one tool result floods the file.
ARGS_LIMIT = 6000
RESULT_LIMIT = 6000
MODEL_TEXT_LIMIT = 8000
THINKING_LIMIT = 8000


def plain_result(result: Any) -> str:
    """A tool result as plain text.

    The Claude SDK solver once stored each Bash result as the printed form of a
    Python dict ({'stdout': ...}). Pull the output back out of those, and leave a
    plain string as it is, so old and new traces read the same.
    """
    if not isinstance(result, str):
        return str(result or "")
    text = result.strip()
    if text.startswith("{") and ("'stdout'" in text or '"stdout"' in text):
        try:
            import ast
            data = ast.literal_eval(text)
            if isinstance(data, dict):
                out = "\n".join(str(data.get(k, "")) for k in ("stdout", "stderr") if data.get(k))
                return out or text
        except (ValueError, SyntaxError):
            pass
    return result


def _sanitize(s: str) -> str:
    return s.replace("/", "_").replace(" ", "_")


def verdict_of(display: str) -> str:
    """Classify the text a flag submission returned.

    "INCORRECT" contains "CORRECT", so match the start of the text, not a substring.
    """
    text = display.strip().upper()
    if text.startswith("DRY RUN"):
        return "dry_run"
    if "FLAG ALREADY CONFIRMED" in text:
        return "late"
    if text.startswith(("CORRECT", "ALREADY SOLVED")):
        return "accepted"
    if text.startswith("INCORRECT"):
        return "duplicate" if "ALREADY TRIED" in text else "rejected"
    if text.startswith("COOLDOWN"):
        return "held"
    if text.startswith("UNVERIFIED"):
        return "unverified"
    return "error"


def _start_ticks(pid: int) -> str:
    """Kernel start time of a process, so a reused pid is not mistaken for it."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        return stat.rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return ""


def process_stamp() -> str:
    pid = os.getpid()
    return f"{pid}:{_start_ticks(pid)}"


def process_alive(stamp: str) -> bool:
    pid_text, _, ticks = stamp.partition(":")
    if not pid_text.isdigit():
        return False
    pid = int(pid_text)
    if ticks:
        return _start_ticks(pid) == ticks
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


class SolverTracer:
    """Append-only JSONL event tracer. Flushes every write for tail -f streaming.

    `spec` is the full model spec. Two solvers can run the same model at
    different effort levels, so the model id alone does not name a file.
    """

    def __init__(
        self, challenge_name: str, spec: str, log_dir: str = "logs", opened: float | None = None
    ) -> None:
        folder = Path(log_dir)
        folder.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d-%H%M%S")
        stem = f"trace-{_sanitize(challenge_name)}-{_sanitize(spec)}-{ts}"
        self._fh, self.path = self._open_new(folder, stem)
        atexit.register(self._close)
        self._write({
            "ts": opened or time.time(), "type": "open", "v": SCHEMA, "challenge": challenge_name,
            "spec": spec, "proc": process_stamp(),
        })

    @staticmethod
    def _open_new(folder: Path, stem: str):
        """Open a file no other solver holds, even within the same second."""
        n = 1
        while True:
            path = folder / (f"{stem}.jsonl" if n == 1 else f"{stem}-{n}.jsonl")
            try:
                fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_EXCL, 0o644)
                return os.fdopen(fd, "a"), str(path)
            except FileExistsError:
                n += 1

    def close(self) -> None:
        """Explicitly close the trace file. Safe to call multiple times."""
        if not self._fh.closed:
            try:
                self._fh.close()
            except Exception:
                pass

    _close = close  # atexit compat

    def _write(self, event: dict) -> None:
        try:
            self._fh.write(json.dumps({"ts": time.time(), **event}) + "\n")
            self._fh.flush()
        except Exception:
            pass

    def start(self, meta: Any, model_id: str) -> None:
        self._write({
            "type": "start", "challenge": meta.name, "model": model_id,
            "category": meta.category, "value": meta.value,
        })

    def tool_call(self, tool_name: str, args: dict | str, step: int) -> None:
        args_str = args if isinstance(args, str) else json.dumps(args)
        self._write({"type": "tool_call", "tool": tool_name, "args": args_str[:ARGS_LIMIT], "step": step})

    def tool_result(self, tool_name: str, result: str, step: int) -> None:
        self._write({"type": "tool_result", "tool": tool_name, "result": result[:RESULT_LIMIT], "step": step})

    def thinking(self, text: str, step: int) -> None:
        """A model's reasoning, kept apart from what it says, so the page can fold it away."""
        if text.strip():
            self._write({"type": "thinking", "text": text[:THINKING_LIMIT], "step": step})

    def submission(self, flag: str, display: str, step: int) -> None:
        """Record a flag the solver tried to submit, and what came back."""
        self._write({"type": "submission", "flag": flag.strip()[:500], "verdict": verdict_of(display),
                      "display": display[:500], "step": step})

    def model_response(self, text: str, step: int, input_tokens: int = 0, output_tokens: int = 0) -> None:
        self._write({"type": "model_response", "text": text[:MODEL_TEXT_LIMIT], "step": step,
                      "input_tokens": input_tokens, "output_tokens": output_tokens})

    def usage(self, input_tokens: int, output_tokens: int, cache_read: int, cost_usd: float) -> None:
        self._write({"type": "usage", "input_tokens": input_tokens, "output_tokens": output_tokens,
                      "cache_read_tokens": cache_read, "cost_usd": round(cost_usd, 6)})

    def sandbox(self, box: Any) -> None:
        """Name the container, so Docker's numbers can be put beside the agent."""
        self._write({"type": "sandbox", "container": box.container_id[:12]})

    def limit(self, maker: str, windows: list[dict[str, Any]], plan: str = "") -> None:
        """Record how much of the subscription is used. See backend/limits.py for the shape."""
        if windows:
            self._write({"type": "limit", "maker": maker, "plan": plan, "windows": windows})

    def event(self, kind: str, **kwargs) -> None:
        self._write({"type": kind, **kwargs})


def log_coordinator(kind: str, log_dir: str = "logs", **fields) -> None:
    """Append one coordinator action (spawn, kill, broadcast, submission)."""
    try:
        folder = Path(log_dir)
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / COORDINATOR_LOG, "a") as fh:
            fh.write(json.dumps({"ts": time.time(), "type": kind, **fields}) + "\n")
    except Exception:
        pass


def write_board(stubs: list[dict[str, Any]], solved: set[str], log_dir: str = "logs", site: str = "") -> None:
    """Save the competition's challenge list, so unstarted challenges are visible too."""
    board = {
        "ts": time.time(),
        "site": site,
        "challenges": [
            {"name": c["name"], "category": c.get("category") or "", "value": c.get("value") or 0,
             "solves": c.get("solves") or 0, "solved": c["name"] in solved}
            for c in stubs if c.get("name")
        ],
    }
    try:
        folder = Path(log_dir)
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / f"{BOARD_FILE}.tmp"
        tmp.write_text(json.dumps(board))
        tmp.replace(folder / BOARD_FILE)
    except Exception:
        pass
