"""Platform protocol: the surface the rest of the engine depends on.

CTFd is the full-featured platform (listing, polling, pulling, submitting).
HTB and generic-web are submit-only (you solve a local challenge and push the
flag to the remote). Local verifies against metadata and never hits the network.
The protocol deliberately matches CTFdClient's existing method names so the
existing call sites do not change.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from backend.ctfd import SubmitResult  # re-exported for adapters

__all__ = ["Platform", "SubmitResult"]


@runtime_checkable
class Platform(Protocol):
    async def submit_flag(self, challenge_name: str, flag: str) -> SubmitResult: ...
    async def fetch_all_challenges(self) -> list[dict[str, Any]]: ...
    async def fetch_challenge_stubs(self) -> list[dict[str, Any]]: ...
    async def fetch_solved_names(self) -> set[str]: ...
    async def pull_challenge(self, challenge: dict[str, Any], output_dir: str) -> str: ...
    def supports_polling(self) -> bool: ...
    async def close(self) -> None: ...
