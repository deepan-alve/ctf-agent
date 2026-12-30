"""The CTF sites you play on: where they are and how to sign in.

They live in one owner-only file outside the project (~/.config/ctf-agent/sites.json),
so a token cannot end up in a git checkout or in a solver's container. Tokens go in
and never come out again: a page only ever sees what `public()` returns.

`ctf-solve --site <id>` runs against a saved site.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import yaml

from backend.ctfd import CTFdClient, file_name

SECRET = ("token", "password")
# Addresses people copy from the browser while they look at the CTF.
_PAGES = re.compile(r"/(challenges|login|register|scoreboard|settings|users|teams|team|user|rules|notifications)(/.*)?$")


def default_path() -> Path:
    if chosen := os.environ.get("CTF_SITES_FILE"):
        return Path(chosen)
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "ctf-agent" / "sites.json"


def clean_url(raw: str) -> str:
    """'play.example.com/challenges' -> 'https://play.example.com'."""
    text = raw.strip()
    if "://" not in text:
        local = re.match(r"(localhost|127\.0\.0\.1)(:|/|$)", text)
        text = f"{'http' if local else 'https'}://{text}"
    try:
        parts = urlsplit(text)
        usable = parts.hostname and parts.scheme in ("http", "https") and " " not in text and parts.port != 0
    except ValueError:
        usable = False
    if not usable:
        raise ValueError("That is not a web address.")
    if parts.username or parts.password:
        raise ValueError("Leave the sign-in out of the address. It has its own field.")
    return f"{parts.scheme}://{parts.netloc}{_PAGES.sub('', parts.path.rstrip('/'))}"


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "site"


def explain(error: Exception, url: str) -> str:
    """Say what went wrong in terms of what to change."""
    host = urlsplit(url).netloc
    if isinstance(error, httpx.HTTPStatusError):
        code, body = error.response.status_code, error.response.text
        if m := re.search(r"has (not started yet|ended|been paused|is paused)", body):
            return f"The CTF {m.group(0)}."
        if code == 401:
            return "The site does not know this token. Make a new one in your account settings there."
        if code == 403:
            return "The site said no. The CTF may be closed, or your account may need a team or a verified email."
        if code == 429:
            return "The site wants fewer requests. Try again in a minute."
        if code >= 500:
            return f"The site answered with an error of its own ({code})."
        return f"{host} does not answer like a CTFd site. Only CTFd sites can be added."
    if isinstance(error, httpx.TimeoutException):
        return f"{host} took too long to answer."
    if isinstance(error, httpx.HTTPError):
        return f"Could not reach {host}. Check the address."
    if isinstance(error, ValueError | KeyError | AttributeError | TypeError):  # not JSON, or not CTFd's JSON
        return f"{host} does not answer like a CTFd site. Only CTFd sites can be added."
    if "bad credentials" in str(error):
        return "The site does not accept this username and password."
    if "nonce" in str(error):
        return f"{host} has no CTFd sign-in page. Only CTFd sites can be added."
    return str(error)[:200] or "Something went wrong."


def connect(site: dict[str, Any]) -> CTFdClient:
    return CTFdClient(base_url=site["url"], token=site.get("token", ""),
                      username=site.get("username", ""), password=site.get("password", ""))


class Sites:
    def __init__(self, path: Path, challenges: Path, connect: Callable[[dict[str, Any]], Any] = connect) -> None:
        self.path, self.challenges, self._connect = path, challenges, connect
        self._pulls: dict[str, dict[str, Any]] = {}
        self._tasks: set[asyncio.Task] = set()

    # -- the file

    def _load(self) -> list[dict[str, Any]]:
        try:
            return list(json.loads(self.path.read_text())["sites"])
        except FileNotFoundError:
            return []

    def _save(self, sites: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_suffix(f".{os.getpid()}.tmp")
        tmp.unlink(missing_ok=True)
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as fh:
            json.dump({"sites": sites}, fh, indent=1)
        tmp.replace(self.path)

    def get(self, site_id: str) -> dict[str, Any]:
        """One site with its secrets. For the engine, never for a page."""
        for site in self._load():
            if site["id"] == site_id:
                return site
        raise KeyError(site_id)

    def _update(self, site_id: str, **fields) -> dict[str, Any]:
        sites = self._load()
        site = next((s for s in sites if s["id"] == site_id), None)
        if site is None:
            raise KeyError(site_id)
        site.update(fields)
        self._save(sites)
        return site

    # -- what a page may see

    def folder(self, site_id: str) -> Path:
        return self.challenges / site_id

    def public(self, site: dict[str, Any]) -> dict[str, Any]:
        check = site.get("check") or {}
        here = set(self._names(site["id"]))
        return {
            "id": site["id"], "name": site["name"], "url": site["url"],
            "signs_in": "token" if site.get("token") else "password", "username": site.get("username", ""),
            "added": site.get("added"),
            "check": {**check, "challenges": [{**c, "here": c["name"] in here} for c in check.get("challenges", [])]},
            "pull": self._pulls.get(site["id"]),
        }

    def listing(self) -> list[dict[str, Any]]:
        return [self.public(s) for s in self._load()]

    def _names(self, site_id: str) -> list[str]:
        out = []
        for meta in self.folder(site_id).glob("*/metadata.yml"):
            try:
                out.append(str((yaml.safe_load(meta.read_text()) or {}).get("name") or ""))
            except (OSError, yaml.YAMLError, AttributeError):
                continue
        return out

    def solved(self) -> dict[str, set[str]]:
        """Site id -> the challenges it says are solved, as of the last check."""
        try:
            sites = self._load()
        except (OSError, ValueError, KeyError):
            return {}
        return {s["id"]: {c["name"] for c in (s.get("check") or {}).get("challenges", []) if c["solved"]} for s in sites}

    # -- add, change, remove

    @staticmethod
    def _sign_in(data: dict[str, Any], old: dict[str, Any] | None = None) -> dict[str, str]:
        """The new secrets, or the saved ones when the form left them empty."""
        token, user = str(data.get("token") or "").strip(), str(data.get("username") or "").strip()
        password = str(data.get("password") or "")
        if token:
            return {"token": token, "username": "", "password": ""}
        if user and password:
            return {"token": "", "username": user, "password": password}
        if old and (old.get("token") and not user or old.get("username") == user and old.get("password")):
            return {k: old.get(k, "") for k in ("token", "username", "password")}
        raise ValueError("Give a token, or a username and password.")

    async def add(self, data: dict[str, Any]) -> dict[str, Any]:
        """Save a site if it answers. `anyway` saves it even when it does not."""
        url = clean_url(str(data.get("url") or ""))
        name = " ".join(str(data.get("name") or "").split())[:60] or urlsplit(url).netloc
        site = {"name": name, "url": url, **self._sign_in(data), "added": time.time()}
        twin = next((s["name"] for s in self._load() if s["url"] == url), None)
        if twin and not data.get("anyway"):
            return {"saved": False, "error": f"This address is already saved as {twin}."}
        site["check"] = await self._ask(site)
        if site["check"]["error"] and not data.get("anyway"):
            return {"saved": False, "error": site["check"]["error"]}
        sites = self._load()
        taken = {s["id"] for s in sites}
        base = _slug(name)
        site["id"] = next(i for n in range(1, 1000) if (i := base if n == 1 else f"{base}-{n}") not in taken)
        self._save([*sites, site])
        return {"saved": True, "site": self.public(site)}

    async def change(self, site_id: str, data: dict[str, Any]) -> dict[str, Any]:
        old = self.get(site_id)
        url = clean_url(str(data.get("url") or old["url"]))
        moved = urlsplit(url).netloc != urlsplit(old["url"]).netloc
        # A saved token belongs to the site it was made on. Never send it to another one.
        fields = {
            "name": " ".join(str(data.get("name") or old["name"]).split())[:60], "url": url,
            **self._sign_in(data, None if moved else old),
        }
        fields["check"] = await self._ask({**old, **fields})
        if fields["check"]["error"] and not data.get("anyway"):
            return {"saved": False, "error": fields["check"]["error"]}
        return {"saved": True, "site": self.public(self._update(site_id, **fields))}

    def remove(self, site_id: str) -> None:
        """Forget a site and its token. Downloaded challenges stay."""
        self.get(site_id)
        self._save([s for s in self._load() if s["id"] != site_id])
        self._pulls.pop(site_id, None)

    # -- talk to the site

    async def _ask(self, site: dict[str, Any]) -> dict[str, Any]:
        client = self._connect(site)
        try:
            stubs = await client.fetch_challenge_stubs()
            me = await client.whoami()
            solved = await client.fetch_solved_names()
            return {
                "at": time.time(), "error": None, "me": str(me.get("name") or ""), "score": me.get("score"),
                "place": me.get("place"),
                "challenges": [{"name": str(c["name"]), "category": c.get("category") or "", "value": c.get("value") or 0,
                                "solves": c.get("solves") or 0, "solved": bool(c.get("solved_by_me")) or c["name"] in solved} for c in stubs],
            }
        except Exception as e:
            return {"at": time.time(), "error": explain(e, site["url"]), "challenges": []}
        finally:
            await client.close()

    async def check(self, site_id: str) -> dict[str, Any]:
        """Ask the site again. A failed check keeps the last good challenge list."""
        site = self.get(site_id)
        said = await self._ask(site)
        if said["error"]:
            said = {**(site.get("check") or {}), "challenges": (site.get("check") or {}).get("challenges", []),
                    "at": said["at"], "error": said["error"]}
        return self.public(self._update(site_id, check=said))

    def pull(self, site_id: str) -> dict[str, Any]:
        """Download every challenge in the background. `pull` in the listing says how far it is."""
        site = self.get(site_id)
        now = self._pulls.get(site_id)
        if not (now and now["running"]):
            self._pulls[site_id] = {"running": True, "done": 0, "total": 0, "failed": [], "error": None}
            task = asyncio.get_running_loop().create_task(self._pull(site, self._pulls[site_id]))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        return self.public(site)

    async def _pull(self, site: dict[str, Any], now: dict[str, Any]) -> None:
        client = self._connect(site)
        try:
            stubs = await client.fetch_challenge_stubs()
            now["total"] = len(stubs)
            for stub in stubs:
                try:
                    full = await client.fetch_challenge(stub["id"])
                    folder = Path(await client.pull_challenge(full, str(self.folder(site["id"]))))
                    # The client logs a file it could not get and goes on, so look.
                    if any(not (folder / "distfiles" / file_name(f)).exists() for f in full.get("files") or []):
                        now["failed"].append(stub["name"])
                except Exception:
                    now["failed"].append(stub["name"])
                now["done"] += 1
        except Exception as e:
            now["error"] = explain(e, site["url"])
        finally:
            now["running"] = False
            await client.close()


def use_site(settings, site_id: str) -> Path:
    """Point the engine at a saved site. Returns the folder for its challenges."""
    sites = Sites(default_path(), Path("challenges"))
    try:
        site = sites.get(site_id)
    except KeyError:
        known = ", ".join(s["id"] for s in sites.listing()) or "none yet"
        raise ValueError(f"No site called '{site_id}'. Saved sites: {known}. Add one in ctf-dash.") from None
    settings.platform = "ctfd"
    settings.ctfd_url, settings.ctfd_token = site["url"], site.get("token", "")
    settings.ctfd_user, settings.ctfd_pass = site.get("username", ""), site.get("password", "")
    return sites.folder(site_id)
