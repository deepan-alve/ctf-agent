"""What Docker is doing for the agents: the daemon, the sandbox image, and one container per agent.

Only containers this project started are read. Everything else on the machine stays out of it.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import aiodocker

from backend.governor import compute_budget
from backend.sandbox import CONTAINER_LABEL

KEEP_S = 2.5  # several open pages share one reading


def _when(stamp: str) -> float | None:
    """Docker writes nanoseconds, and year 1 for "never"."""
    try:
        at = datetime.fromisoformat(re.sub(r"\.(\d{1,6})\d*", r".\1", stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
    return at if at > 0 else None


def read_stats(now: dict[str, Any]) -> dict[str, float | None]:
    """Cores and bytes in use, counted the way `docker stats` does it."""
    cpu, before = now.get("cpu_stats") or {}, now.get("precpu_stats") or {}
    used = (cpu.get("cpu_usage") or {}).get("total_usage", 0) - (before.get("cpu_usage") or {}).get("total_usage", 0)
    total = cpu.get("system_cpu_usage", 0) - before.get("system_cpu_usage", 0)
    mem = now.get("memory_stats") or {}
    cache = (mem.get("stats") or {}).get("inactive_file", 0)
    return {"cpu": round(used / total * cpu.get("online_cpus", 1), 3) if total > 0 and used >= 0 else None,
            "mem": max(0, mem["usage"] - cache) if "usage" in mem else None}


def host() -> dict[str, Any]:
    """How busy the machine itself is."""
    mem = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, _, value = line.partition(":")
            mem[key] = int(value.split()[0]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    total = mem.get("MemTotal", 0)
    return {"cores": os.cpu_count() or 1, "load": round(os.getloadavg()[0], 2), "mem_total": total,
            "mem_used": total - mem.get("MemAvailable", total)}


class Dock:
    def __init__(self, settings: Any) -> None:
        self.settings = settings
        self._last: dict[bool, tuple[float, dict[str, Any]]] = {}
        self._lock = asyncio.Lock()

    async def read(self, stats: bool = True) -> dict[str, Any]:
        """`stats` adds CPU and memory, which takes Docker a second or two to measure."""
        async with self._lock:
            at, seen = self._last.get(stats, (0.0, {}))
            if time.monotonic() - at > KEEP_S or not seen:
                seen = await self._read(stats)
                self._last[stats] = (time.monotonic(), seen)
            return seen

    async def _read(self, stats: bool) -> dict[str, Any]:
        budget = compute_budget(self.settings)
        out: dict[str, Any] = {
            "up": False, "error": None, "version": None, "image": None, "image_name": self.settings.sandbox_image,
            "containers": [], "room": budget.max_concurrent, "each_mem": budget.per_container_memory,
            "each_cpus": budget.per_container_cpus, "host": host(),
        }
        docker = None
        try:
            async with asyncio.timeout(12):
                docker = aiodocker.Docker()
                out["version"] = (await docker.version()).get("Version")
                out["up"] = True
                try:
                    image = await docker.images.inspect(out["image_name"])
                    out["image"] = {"size": image.get("Size") or 0, "built": _when(image.get("Created") or "")}
                except aiodocker.exceptions.DockerError:
                    pass
                found = await docker.containers.list(all=True, filters={"label": [CONTAINER_LABEL]})
                out["containers"] = [c for c in await asyncio.gather(*(self._one(c, stats) for c in found)) if c]
                out["containers"].sort(key=lambda c: c["started"] or 0)
        except TimeoutError:
            out["error"] = "Docker took too long to answer."
        except Exception as e:
            denied = "ermission" in str(e)
            out["error"] = "This user may not use Docker." if denied else "Docker is not running."
        finally:
            if docker:
                await docker.close()
        return out

    async def _one(self, c: Any, stats: bool) -> dict[str, Any] | None:
        try:
            info = await c.show()
            state, limits = info["State"], info.get("HostConfig") or {}
            row = {"id": info["Id"][:12], "state": state.get("Status") or "unknown", "started": _when(state.get("StartedAt") or ""),
                   "oom": bool(state.get("OOMKilled")), "exit": state.get("ExitCode"),
                   "cpus": (limits.get("NanoCpus") or 0) / 1e9 or None, "mem_limit": limits.get("Memory") or None,
                   "cpu": None, "mem": None}
            if stats and state.get("Running"):
                got = await c.stats(stream=False)
                row.update(read_stats(got[0] if isinstance(got, list) else got))
            return row
        except aiodocker.exceptions.DockerError:
            return None  # it ended while we looked
