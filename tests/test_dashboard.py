import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.dashboard import create_app
from backend.fleet import Fleet
from backend.sites import Sites
from backend.tracing import SolverTracer


class FakeSite:
    """A CTFd site that knows one token."""

    def __init__(self, site):
        self.token = site["token"]

    async def fetch_challenge_stubs(self):
        if self.token != "good":
            raise RuntimeError("CTFd login failed: bad credentials")
        return [{"id": 1, "name": "Tide", "category": "crypto", "value": 100, "solves": 3}]

    async def whoami(self):
        return {"name": "crew", "score": 100}

    async def fetch_solved_names(self):
        return {"Tide"}

    async def fetch_challenge(self, challenge_id):
        return {"name": "Tide", "category": "crypto", "value": 100, "files": []}

    async def pull_challenge(self, challenge, folder):
        made = Path(folder) / "tide"
        made.mkdir(parents=True, exist_ok=True)
        (made / "metadata.yml").write_text("name: Tide\ncategory: crypto\nvalue: 100\n")
        return str(made)

    async def close(self):
        pass


class FakeLimits:
    ask = {"claude": None}

    async def refresh(self, maker):
        pass

    def read(self, heard, *, ask=True):
        return [{"maker": m, **said} for m, said in heard.items()]


class FakeDock:
    async def read(self, stats=True):
        return {"up": True, "containers": []}


class Dashboard(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "writeups").mkdir()
        (root / "writeups" / "web.md").write_text("# web\n\n- Category: web\n\n## Approach\n\nRead the cookie.\n")
        (root / "secret.md").write_text("not a writeup")
        self.tracer = SolverTracer("web", "codex/gpt-5.4", str(root / "logs"))
        self.addCleanup(self.tracer.close)
        self.id = Path(self.tracer.path).stem
        self.sites = Sites(root / "keys" / "sites.json", root / "challenges", FakeSite)
        app = create_app(Fleet(root / "logs", root / "challenges", root / "writeups", self.sites.solved), self.sites, FakeLimits(), FakeDock())
        self.http = TestClient(app, base_url="http://127.0.0.1:8008")


class Server(Dashboard):
    def test_state_is_304_until_something_happens(self):
        self.tracer.event("finish", status="gave_up")
        self.tracer.event("stop", step_count=0)
        first = self.http.get("/api/state")

        def poll():
            return self.http.get("/api/state", headers={"If-None-Match": first.headers["etag"]}).status_code

        self.assertEqual(poll(), 304)
        self.tracer.event("finding", text="The key is reused.")
        self.assertEqual(poll(), 200)

    def test_trace_sends_only_what_is_new(self):
        self.tracer.tool_call("Bash", {"command": "id"}, 1)
        self.assertEqual(self.http.get(f"/api/trace/{self.id}").json()["total"], 2)
        self.assertEqual([e["type"] for e in self.http.get(f"/api/trace/{self.id}?after=1").json()["events"]], ["tool_call"])
        self.assertEqual(self.http.get("/api/trace/nope").status_code, 404)

    def test_writeups_stay_in_their_folder(self):
        self.assertEqual(self.http.get("/api/writeups").json()["writeups"][0]["approach"], "Read the cookie.")
        self.assertIn("# web", self.http.get("/api/writeups/web").json()["text"])
        for name in ("..%2Fsecret", "%2E%2E%2Fsecret", "nope"):
            with self.subTest(name):
                self.assertEqual(self.http.get(f"/api/writeups/{name}").status_code, 404)

    def test_every_address_serves_the_page_with_its_policy(self):
        for path in ("/", "/agents/x", "/challenges/a%20b"):
            with self.subTest(path):
                r = self.http.get(path)
                self.assertIn('id="app"', r.text)
                self.assertIn("default-src 'none'", r.headers["content-security-policy"])
        self.assertEqual(self.http.get("/api/nope").status_code, 404)

    def test_every_file_the_page_loads_exists(self):
        import re

        page = self.http.get("/").text
        for path in re.findall(r'(?:src|href)="(/static/[^"]+)"', page):
            with self.subTest(path):
                self.assertEqual(self.http.get(path).status_code, 200)

    def test_the_previous_page_still_works(self):
        self.assertEqual(self.http.get("/v1").status_code, 200)
        runs = self.http.get("/api/runs").json()
        self.assertEqual((runs["running"], runs["runs"][0]["challenge"], runs["runs"][0]["tokens"]), (1, "web", 0))
        self.assertEqual(self.http.get(f"/api/run/{self.id}.jsonl").json()["summary"]["model"], "codex/gpt-5.4")


class SavedSites(Dashboard):
    def setUp(self):
        super().setUp()
        self.added = self.http.post("/api/sites", json={"name": "Harbour CTF", "url": "ctf.example.com/challenges", "token": "good"}).json()

    def test_a_token_goes_in_and_never_comes_out(self):
        site = self.added["site"]
        self.assertEqual((site["id"], site["url"], site["check"]["me"]), ("harbour-ctf", "https://ctf.example.com", "crew"))
        self.assertNotIn("good", self.http.get("/api/sites").text)
        self.assertEqual(self.sites.get("harbour-ctf")["token"], "good")
        self.assertEqual(self.sites.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.sites.path.parent.stat().st_mode & 0o777, 0o700)

    def test_a_site_that_says_no_is_kept_only_when_asked(self):
        bad = {"url": "https://other.example.com", "token": "wrong"}
        said = self.http.post("/api/sites", json=bad).json()
        self.assertFalse(said["saved"])
        self.assertIn("does not accept", said["error"])
        self.assertEqual(len(self.http.get("/api/sites").json()["sites"]), 1)
        self.assertTrue(self.http.post("/api/sites", json={**bad, "anyway": True}).json()["saved"])
        for broken in ({"url": "ftp://x", "token": "good"}, {"url": "https://a:b@x.example", "token": "good"}, {"url": "https://x.example"}):
            with self.subTest(broken):
                self.assertFalse(self.http.post("/api/sites", json=broken).json()["saved"])

    def test_a_saved_token_never_goes_to_another_host(self):
        self.assertTrue(self.http.patch("/api/sites/harbour-ctf", json={"name": "Harbour"}).json()["saved"])
        said = self.http.patch("/api/sites/harbour-ctf", json={"url": "https://evil.example.com"}).json()
        self.assertEqual((said["saved"], said["error"]), (False, "Give a token, or a username and password."))
        self.assertEqual(self.sites.get("harbour-ctf")["url"], "https://ctf.example.com")

    def test_downloaded_challenges_join_the_board(self):
        import time

        self.assertNotIn("Tide", [c["name"] for c in self.http.get("/api/state").json()["challenges"]])
        with self.http:  # keeps one event loop alive for the download
            self.http.post("/api/sites/harbour-ctf/pull", json={})
            for _ in range(100):
                site = self.http.get("/api/sites").json()["sites"][0]
                if not site["pull"]["running"]:
                    break
                time.sleep(0.02)
        self.assertEqual((site["pull"]["done"], site["pull"]["failed"], site["check"]["challenges"][0]["here"]), (1, [], True))
        tide = next(c for c in self.http.get("/api/state").json()["challenges"] if c["name"] == "Tide")
        self.assertEqual((tide["site"], tide["state"]), ("harbour-ctf", "accepted"))

    def test_removing_a_site_keeps_its_challenges(self):
        folder = self.sites.folder("harbour-ctf") / "tide"
        folder.mkdir(parents=True)
        self.assertEqual(self.http.request("DELETE", "/api/sites/harbour-ctf", json={}).json(), {"removed": True})
        self.assertNotIn("good", self.sites.path.read_text())
        self.assertTrue(folder.exists())
        self.assertEqual(self.http.request("DELETE", "/api/sites/harbour-ctf", json={}).status_code, 404)

    def test_other_websites_cannot_use_it(self):
        body = {"url": "https://x.example", "token": "good"}
        for name, headers in {
            "another page posts": {"origin": "https://evil.example"},
            "another port posts": {"origin": "http://127.0.0.1:9999"},
            "a plain form posts": {"content-type": "text/plain"},
            "a domain points here": {"host": "evil.example:8008"},
        }.items():
            with self.subTest(name):
                self.assertEqual(self.http.post("/api/sites", json=body, headers=headers).status_code, 403)
        self.assertEqual(self.http.get("/api/state", headers={"host": "evil.example"}).status_code, 403)
        self.assertEqual(self.http.post("/api/sites", json=body, headers={"origin": "http://127.0.0.1:8008"}).status_code, 200)


class Live(Dashboard):
    def test_a_tile_gets_the_end_of_the_trace(self):
        for n in range(1, 10):
            self.tracer.tool_call("Bash", {"command": f"step {n}"}, n)
            self.tracer.tool_result("Bash", "x" * 2000, n)
        self.tracer.usage(1, 1, 1, 0.1)
        (tile,) = self.http.get("/api/live").json()["agents"]
        self.assertEqual(tile["id"], self.id)
        self.assertEqual([e["step"] for e in tile["events"] if e["type"] == "tool_call"], [4, 5, 6, 7, 8, 9])
        self.assertLess(max(len(e.get("result", "")) for e in tile["events"]), 1000)

    def test_limits_come_from_the_newest_trace(self):
        self.tracer.limit("claude", [{"key": "week", "used": 0.1}])
        self.tracer.limit("claude", [{"key": "week", "used": 0.2}])
        (plan,) = self.http.get("/api/system").json()["limits"]
        self.assertEqual((plan["maker"], plan["windows"][0]["used"]), ("claude", 0.2))
        self.assertEqual(self.http.post("/api/limits/nobody", json={}).status_code, 404)


class Demo(unittest.TestCase):
    def test_it_fills_every_page(self):
        from backend.demo import start_demo

        fleet, sites, limits, dock = start_demo()
        s = fleet.state()
        t = s["totals"]
        self.assertEqual((t["challenges"], t["solved"]), (14, 6))
        self.assertGreater(t["working"], 5)
        self.assertGreater(t["waiting"], 0)
        self.assertEqual({f["verdict"] for f in s["flags"]}, {"accepted", "rejected"})
        written = {fleet.writeup(w["name"]).split("Flag: `")[1].split("`")[0] for w in fleet.writeup_list()}
        self.assertEqual(written, {f["flag"] for f in s["flags"] if f["verdict"] == "accepted"})

        import asyncio

        boxes = asyncio.run(dock.read())["containers"]
        self.assertEqual(len({b["id"] for b in boxes}), t["working"] + t["waiting"])
        self.assertEqual([p["maker"] for p in limits.read({})], ["claude", "openai"])
        home, warmup, closed = sites.listing()
        self.assertTrue(all(c["here"] for c in home["check"]["challenges"]))
        self.assertFalse(any(c["here"] for c in warmup["check"]["challenges"]))
        self.assertIn("not started", closed["check"]["error"])


if __name__ == "__main__":
    unittest.main()
