import asyncio
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from backend.config import Settings
from backend.dock import _when, read_stats
from backend.limits import Limits, claude_windows, codex_windows
from backend.sites import Sites, clean_url, connect, use_site


class Plans(unittest.TestCase):
    def test_claude_windows_new_and_old(self):
        new = {"status": "allowed", "rateLimitType": "seven_day", "unifiedWindows": {
            "seven_day": {"utilization": 0.4, "resetsAt": 9, "status": "allowed"},
            "seven_day_opus": {"utilization": 0.9, "resetsAt": 9, "status": "allowed_warning"},
            "five_hour": {"utilization": 0.1, "resetsAt": 5, "status": "allowed"}}}
        self.assertEqual([(w["name"], w["used"]) for w in claude_windows(new)], [("5 hours", 0.1), ("Week", 0.4), ("Week, opus", 0.9)])
        old = claude_windows({"status": "rejected", "rateLimitType": "five_hour", "resetsAt": 5})
        self.assertEqual((old[0]["key"], old[0]["used"], old[0]["status"]), ("5h", None, "rejected"))
        self.assertEqual(claude_windows({}), [])

    def test_codex_windows(self):
        got = codex_windows({"primary": {"usedPercent": 100, "windowDurationMins": 300, "resetsAt": 5},
                             "secondary": {"usedPercent": 3, "windowDurationMins": 10080, "resetsAt": 9}})
        self.assertEqual([(w["name"], w["used"], w["status"]) for w in got], [("5 hours", 1.0, "rejected"), ("Week", 0.03, "allowed")])
        self.assertEqual(codex_windows({"primary": None}), [])

    def test_the_newest_reading_wins_and_an_old_window_is_empty_again(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            week = {"key": "week", "name": "Week", "used": 0.5, "resets": now + 99, "status": "allowed"}
            (Path(tmp) / "limits.json").write_text(json.dumps({"claude": {"at": now - 50, "plan": "", "windows": [week]}}))
            limits = Limits(Path(tmp))
            heard = {"claude": {"at": now - 5, "plan": "", "windows": [{**week, "used": 0.7}, {**week, "key": "5h", "used": 0.9, "resets": now - 1}]}}
            claude, codex = limits.read(heard, ask=False)
            self.assertEqual([w["used"] for w in claude["windows"]], [0.7, 0.0])
            self.assertEqual(limits.read({}, ask=False)[0]["windows"][0]["used"], 0.5)
            self.assertEqual((codex["at"], codex["windows"]), (None, []))

    def test_a_failed_question_keeps_the_last_answer(self):
        async def fail():
            raise FileNotFoundError("codex")

        async def go(limits):
            with patch.dict(limits.ask, openai=fail), self.assertLogs("backend.limits", "WARNING"):
                await limits.refresh("openai")
            return limits.read({}, ask=False)[1]

        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(asyncio.run(go(Limits(Path(tmp))))["error"], "Codex is not installed.")


class Containers(unittest.TestCase):
    def test_stats_are_cores_and_bytes_without_the_file_cache(self):
        got = read_stats({
            "cpu_stats": {"cpu_usage": {"total_usage": 300}, "system_cpu_usage": 2000, "online_cpus": 16},
            "precpu_stats": {"cpu_usage": {"total_usage": 200}, "system_cpu_usage": 1000},
            "memory_stats": {"usage": 900, "stats": {"inactive_file": 100}}})
        self.assertEqual(got, {"cpu": 1.6, "mem": 800})
        self.assertEqual(read_stats({}), {"cpu": None, "mem": None})

    def test_docker_times(self):
        self.assertAlmostEqual(_when("2026-12-29T12:50:31.118335123Z"), 1798548631.118335, places=3)
        self.assertIsNone(_when("0001-01-01T00:00:00Z"))


class Addresses(unittest.TestCase):
    def test_a_pasted_address_becomes_the_site(self):
        for raw, want in {
            "play.example.com": "https://play.example.com",
            " https://ctf.example.com/challenges#Tide ": "https://ctf.example.com",
            "http://10.0.0.2:8000/login?next=/": "http://10.0.0.2:8000",
            "localhost:8000": "http://localhost:8000",
            "https://example.com/ctf/settings": "https://example.com/ctf",
        }.items():
            with self.subTest(raw):
                self.assertEqual(clean_url(raw), want)
        for raw in ("", "https://", "file:///etc/passwd", "https://a b.com", "https://x:99999999"):
            with self.subTest(raw), self.assertRaises(ValueError):
                clean_url(raw)

    def test_errors_say_what_to_change(self):
        def site(reply):
            def make(data):
                client = connect(data)
                client._client = httpx.AsyncClient(base_url=data["url"], transport=httpx.MockTransport(reply))
                return client
            return make

        def refuse(request):
            raise httpx.ConnectError("no route")

        for reply, want in (
            (lambda r: httpx.Response(401, json={}), "does not know this token"),
            (lambda r: httpx.Response(403, text="<h2>Lighthouse has not started yet</h2>"), "The CTF has not started yet."),
            (lambda r: httpx.Response(403, json={}), "need a team"),
            (lambda r: httpx.Response(404, text="nope"), "does not answer like a CTFd site"),
            (lambda r: httpx.Response(302, headers={"location": "/login"}), "does not answer like a CTFd site"),
            (lambda r: httpx.Response(200, text="<html>"), "does not answer like a CTFd site"),
            (refuse, "Could not reach ctf.example.com"),
        ):
            with self.subTest(want), tempfile.TemporaryDirectory() as tmp:
                sites = Sites(Path(tmp) / "sites.json", Path(tmp), site(reply))
                said = asyncio.run(sites.add({"url": "https://ctf.example.com", "token": "t"}))
                self.assertIn(want, said["error"])

    def test_solved_marks_and_a_second_save_of_the_same_address(self):
        def reply(request):
            path = request.url.path
            if path.endswith("/challenges"):
                return httpx.Response(200, json={"data": [{"id": 1, "name": "A", "solved_by_me": True}, {"id": 2, "name": "B"}, {"id": 3, "name": "C"}]})
            if path.endswith("/users/me"):
                return httpx.Response(200, json={"data": {"id": 4, "name": "me"}})
            return httpx.Response(200, json={"data": [{"challenge": {"name": "B"}}]})

        def make(data):
            client = connect(data)
            client._client = httpx.AsyncClient(base_url=data["url"], transport=httpx.MockTransport(reply))
            return client

        with tempfile.TemporaryDirectory() as tmp:
            sites = Sites(Path(tmp) / "sites.json", Path(tmp), make)
            site = {"url": "https://ctf.example.com", "token": "t"}
            first = asyncio.run(sites.add(site))
            self.assertEqual([c["solved"] for c in first["site"]["check"]["challenges"]], [True, True, False])
            self.assertIn("already saved", asyncio.run(sites.add(site))["error"])
            self.assertTrue(asyncio.run(sites.add({**site, "anyway": True}))["saved"])

    def test_the_engine_can_use_a_saved_site(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, CTF_SITES_FILE=f"{tmp}/sites.json"):
            Path(tmp, "sites.json").write_text(json.dumps({"sites": [{"id": "harbour", "name": "H", "url": "https://h.example", "token": "t"}]}))
            settings = Settings(_env_file=None)
            self.assertEqual(use_site(settings, "harbour"), Path("challenges/harbour"))
            self.assertEqual((settings.ctfd_url, settings.ctfd_token, settings.ctfd_user), ("https://h.example", "t", ""))
            with self.assertRaisesRegex(ValueError, "Saved sites: harbour"):
                use_site(settings, "nope")


if __name__ == "__main__":
    unittest.main()
