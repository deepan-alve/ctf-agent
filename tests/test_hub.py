"""The team hub's shared board: claims never overlap, solved ones never come back."""

import tempfile
import unittest
from pathlib import Path

from backend.hub import LEASE_S, Board


def board():
    b = Board(Path(tempfile.mktemp()))
    b.seed("Test", [{"name": "A", "category": "crypto", "value": 100},
                    {"name": "B", "category": "web", "value": 200},
                    {"name": "C", "category": "pwn", "value": 150}])
    return b


class Claims(unittest.TestCase):
    def test_three_machines_get_three_different_challenges(self):
        b = board()
        got = {b.claim("m1")["name"], b.claim("m2")["name"], b.claim("m3")["name"]}
        self.assertEqual(len(got), 3)
        self.assertIsNone(b.claim("m4"), "a 4th machine should get nothing when all are claimed")

    def test_a_solved_challenge_is_never_handed_out_again(self):
        b = board()
        first = b.claim("m1")["name"]
        b.solved("m1", first, "flag{x}")
        b.release("m2", first)  # even a stray release cannot reopen a solved one... it was m1's
        names = {c["name"] for c in (b.claim("m2"), b.claim("m3")) if c}
        self.assertNotIn(first, names)

    def test_release_frees_a_challenge_for_someone_else(self):
        b = board()
        c = b.claim("m1")["name"]
        self.assertIsNone(next((x for x in b.view()["challenges"] if x["name"] == c and x["status"] == "open"), None))
        b.release("m1", c)
        reopened = next(x for x in b.view()["challenges"] if x["name"] == c)
        self.assertEqual(reopened["status"], "open")

    def test_a_lapsed_lease_frees_the_claim(self):
        b = board()
        first = b.claim("m1")["name"]
        b.claim("m2"); b.claim("m3")  # all three now claimed
        self.assertIsNone(b.claim("m4"), "nothing is free while every claim is live")
        b.data["challenges"][first]["lease"] = 1.0  # m1 stopped renewing
        again = b.claim("m4")
        self.assertEqual(again["name"], first, "the lapsed claim should be re-handed out")

    def test_heartbeat_keeps_only_the_owner_s_claim(self):
        b = board()
        c = b.claim("m1")["name"]
        self.assertTrue(b.heartbeat("m1", c))
        self.assertFalse(b.heartbeat("m2", c), "a machine cannot renew someone else's claim")

    def test_seed_does_not_disturb_claims_or_solves(self):
        b = board()
        b.solved("m1", "A", "flag{a}")
        c = b.claim("m2")["name"]
        b.seed("Test", [{"name": "A", "category": "crypto", "value": 100}, {"name": "D", "value": 50}])
        view = {x["name"]: x for x in b.view()["challenges"]}
        self.assertEqual(view["A"]["status"], "solved")
        self.assertEqual(view[c]["status"], "claimed")
        self.assertIn("D", view)

    def test_view_totals(self):
        b = board()
        b.solved("m1", "A", "flag{a}")
        t = b.view()["totals"]
        self.assertEqual((t["solved"], t["points"], t["total"]), (1, 100, 3))


if __name__ == "__main__":
    unittest.main()
