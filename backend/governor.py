"""Resource governor — size container concurrency and limits to the host.

Prevents overloading the machine when solvers run in parallel. Computes a
host-safe max-concurrent container count plus per-container memory and CPU
from real host RAM and cores, replacing the naive challenges*models product
(which on a 16-core / 27 GB laptop asked for 50 containers at 16g each).

Linux-only host introspection via /proc/meminfo and os.cpu_count(); no extra
dependency.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)


def _host_ram_gb() -> float:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                kb = int(line.split()[1])
                return kb / (1024 * 1024)
    except Exception:
        pass
    return 8.0  # conservative fallback if /proc is unavailable


def _host_cores() -> int:
    return os.cpu_count() or 4


@dataclass
class ResourceBudget:
    """A host-safe container budget."""

    max_concurrent: int          # max simultaneous solver containers
    per_container_memory: str    # Docker Memory string, e.g. "4g"
    per_container_cpus: float    # Docker NanoCpus / 1e9, e.g. 2.0
    host_cores: int
    host_ram_gb: float

    def log(self) -> None:
        logger.info(
            "ResourceGovernor: host %d cores / %.1f GB -> max_concurrent=%d, "
            "per-container %s RAM / %.1f CPU",
            self.host_cores,
            self.host_ram_gb,
            self.max_concurrent,
            self.per_container_memory,
            self.per_container_cpus,
        )


def compute_budget(settings, requested: int | None = None) -> ResourceBudget:
    """Compute a host-safe resource budget.

    Knobs (read from settings, with safe defaults):
      ram_reserve_fraction  fraction of host RAM usable (default 0.7)
      core_reserve          cores held back for the desktop (default 2)
      per_container_ram_gb  RAM per solver container (default 4)
      container_cpus        CPUs per solver container (default 2)
      max_concurrent_cap    hard ceiling on parallel containers (default 10)

    requested: an upper hint such as challenges*models. The governor never
    exceeds what the host can bear regardless of this value.
    """
    cores = _host_cores()
    ram_gb = _host_ram_gb()

    reserve_fraction = float(getattr(settings, "ram_reserve_fraction", 0.7))
    core_reserve = int(getattr(settings, "core_reserve", 2))
    per_ram_gb = int(getattr(settings, "per_container_ram_gb", 4))
    per_cpus = float(getattr(settings, "container_cpus", 2))
    cap = int(getattr(settings, "max_concurrent_cap", 10))

    usable_ram = ram_gb * reserve_fraction
    usable_cores = max(1, cores - core_reserve)

    by_ram = int(usable_ram // per_ram_gb) if per_ram_gb > 0 else cap
    by_cpu = int(usable_cores // per_cpus) if per_cpus > 0 else cap

    max_concurrent = max(1, min(by_ram, by_cpu, cap))
    if requested is not None and requested > 0:
        max_concurrent = max(1, min(max_concurrent, requested))

    return ResourceBudget(
        max_concurrent=max_concurrent,
        per_container_memory=f"{per_ram_gb}g",
        per_container_cpus=per_cpus,
        host_cores=cores,
        host_ram_gb=ram_gb,
    )
