"""Hack The Box submit-only platform (experimental).

HTB's flag API is not cleanly documented and differs between Labs and the CTF
platform; community sources point to a Bearer token and a challenge-based
submit. This adapter targets the HTB CTF API shape and is built on the generic
web adapter so the request logic is shared and tested. Verify the endpoint and
token against your own HTB instance before relying on it; override htb_base_url
if your endpoint differs.
"""

from __future__ import annotations

import json as _json

from backend.platforms.web import GenericWebPlatform


class HTBPlatform(GenericWebPlatform):
    def __init__(self, base_url: str = "https://ctf.hackthebox.com", token: str = "") -> None:
        base = (base_url or "https://ctf.hackthebox.com").rstrip("/")
        super().__init__(
            submit_url=f"{base}/api/flag",
            flag_field="flag",
            challenge_field="challenge",
            success_regex="correct|solved|accepted|owned",
            headers_json=_json.dumps(
                {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
            ),
        )
