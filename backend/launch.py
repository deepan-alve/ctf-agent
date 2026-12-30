"""Start a solve from the dashboard, as its own process.

The dashboard never solves in its own process, only reads files. To start an
agent from a page, it launches `python -m backend.cli --challenge ...` detached,
with the dashboard's own (plan-backed, no API key) environment, and points its
output at a log file. The new agent's traces then show up through the normal poll.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from backend.fleet import brand_of, model_label
from backend.models import DEFAULT_MODELS, effort_from_spec


def selectable_models(settings: Any) -> list[dict[str, Any]]:
    """The models a person can start or switch to, newest racers first, specialist last."""
    specs = list(DEFAULT_MODELS)
    fallback = getattr(settings, "refusal_fallback_spec", "") or ""
    if fallback and fallback not in specs:
        specs.append(fallback)
    out = []
    for spec in specs:
        brand = brand_of(spec)
        out.append({
            "spec": spec,
            "label": model_label(spec),
            "effort": effort_from_spec(spec),
            "brand": brand,
            "specialist": brand == "deepseek",
            "needs_key": brand == "deepseek" and not getattr(settings, "deepseek_api_key", ""),
        })
    return out


def start_solve(
    *,
    challenge_dir: str,
    logs_dir: str,
    models: list[str],
    no_submit: bool,
    site: str = "",
    first_message: str = "",
    wait_s: float = 6.0,
) -> dict[str, Any]:
    """Launch one detached solve. Returns {started, error, log}."""
    folder = Path(challenge_dir)
    if not (folder / "metadata.yml").exists():
        return {"started": False, "error": f"No metadata.yml in {challenge_dir}."}

    argv = [sys.executable, "-m", "backend.cli", "--challenge", str(folder)]
    for m in models:
        argv += ["--models", m]
    if no_submit:
        argv.append("--no-submit")
    if site:
        argv += ["--site", site]
    if first_message:
        argv += ["--say", first_message]

    # The dashboard's own environment already uses the plan accounts; make sure no
    # Anthropic key or base override sneaks in and bills per token (or redirects the
    # subscription models). DeepSeek's key, if present, is left in place.
    env = {k: v for k, v in os.environ.items()
           if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")}

    log_root = Path(logs_dir) / "starts"
    log_root.mkdir(parents=True, exist_ok=True)
    log_path = log_root / f"start-{folder.name}-{time.strftime('%Y%m%d-%H%M%S')}.log"
    log = open(log_path, "w")
    try:
        proc = subprocess.Popen(
            argv, cwd=str(Path(logs_dir).parent), env=env,
            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except Exception as e:
        log.close()
        return {"started": False, "error": str(e)}

    # Give it a moment; if it dies at once, hand back the last line of its log.
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            tail = _tail(log_path)
            return {"started": False, "error": tail or f"The solve exited ({proc.returncode}).", "log": str(log_path)}
        time.sleep(0.3)
    return {"started": True, "pid": proc.pid, "log": str(log_path)}


def _tail(path: Path, lines: int = 6) -> str:
    try:
        return "\n".join(path.read_text(errors="replace").strip().splitlines()[-lines:])
    except OSError:
        return ""
