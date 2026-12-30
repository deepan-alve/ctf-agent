"""Generic web submit-only platform: POST a flag to a configurable endpoint.

Covers arbitrary CTF sites and flag pages. No listing or polling: you solve a
local challenge and this submits the flag to the configured URL.
"""

from __future__ import annotations

import json as _json
import re
from typing import Any

import httpx

from backend.ctfd import SubmitResult


class GenericWebPlatform:
    def __init__(
        self,
        submit_url: str,
        flag_field: str = "flag",
        challenge_field: str = "",
        success_regex: str = "correct|solved|accepted",
        headers_json: str = "",
        method: str = "POST",
    ) -> None:
        self.submit_url = submit_url
        self.flag_field = flag_field or "flag"
        self.challenge_field = challenge_field
        self.success_re = re.compile(success_regex or "correct", re.IGNORECASE)
        self.already_re = re.compile(r"already", re.IGNORECASE)
        try:
            self.headers = _json.loads(headers_json) if headers_json else {}
        except Exception:
            self.headers = {}
        self.method = (method or "POST").upper()
        self._client: httpx.AsyncClient | None = None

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

    async def _ensure(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(verify=False, timeout=30.0, follow_redirects=True)
        return self._client

    async def submit_flag(self, challenge_name: str, flag: str) -> SubmitResult:
        if not self.submit_url:
            return SubmitResult("unknown", "no submit_url", "No web submit_url configured.")
        body: dict[str, Any] = {self.flag_field: flag}
        if self.challenge_field:
            body[self.challenge_field] = challenge_name
        client = await self._ensure()
        try:
            resp = await client.request(self.method, self.submit_url, json=body, headers=self.headers)
        except Exception as e:
            return SubmitResult("unknown", str(e), f"submit error: {e}")
        text = resp.text or ""
        if resp.status_code < 400 and self.success_re.search(text):
            if self.already_re.search(text):
                return SubmitResult("already_solved", text[:200], f'ALREADY SOLVED: "{flag}" accepted.')
            return SubmitResult("correct", text[:200], f'CORRECT: "{flag}" accepted.')
        return SubmitResult(
            "incorrect", text[:200], f'INCORRECT: "{flag}" rejected (HTTP {resp.status_code}).'
        )

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None
