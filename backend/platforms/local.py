"""Local platform: no remote submit.

Verifies a flag against a challenge's metadata.yml `flag` field when present;
otherwise reports that it cannot verify locally. Good for offline practice.
In --no-submit runs the solver self-confirms, so this is only consulted when
you actually submit.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from backend.ctfd import SubmitResult


class LocalPlatform:
    def __init__(self, challenges_root: str = "challenges") -> None:
        self.challenges_root = challenges_root

    def supports_polling(self) -> bool:
        return False

    async def fetch_all_challenges(self) -> list[dict[str, Any]]:
        return []

    async def fetch_challenge_stubs(self) -> list[dict[str, Any]]:
        return []

    async def fetch_solved_names(self) -> set[str]:
        return set()

    async def pull_challenge(self, challenge: dict[str, Any], output_dir: str) -> str:
        return output_dir

    def _expected_flag(self, challenge_name: str) -> str | None:
        root = Path(self.challenges_root)
        if not root.exists():
            return None
        for meta in root.rglob("metadata.yml"):
            try:
                data = yaml.safe_load(meta.read_text()) or {}
            except Exception:
                continue
            if data.get("name") != challenge_name:
                continue
            # A host-only sidecar keeps the answer out of the container (metadata.yml is
            # mounted into the sandbox, flag.txt is not), so local benchmarking is honest.
            side = meta.parent / "flag.txt"
            if side.exists():
                return side.read_text().strip()
            if data.get("flag"):
                return str(data["flag"]).strip()
        return None

    async def submit_flag(self, challenge_name: str, flag: str) -> SubmitResult:
        f = flag.strip()
        expected = self._expected_flag(challenge_name)
        if expected is None:
            return SubmitResult(
                "unknown",
                "no local flag to verify against",
                f'UNVERIFIED: local mode has no known flag for "{challenge_name}".',
            )
        if f == expected:
            return SubmitResult("correct", "match", f'CORRECT: "{f}" matches the local flag.')
        return SubmitResult("incorrect", "mismatch", f'INCORRECT: "{f}" does not match the local flag.')

    async def close(self) -> None:
        return None
