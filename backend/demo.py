"""A simulated CTF for `ctf-dash --demo`.

Writes traces through the real SolverTracer into a temporary folder, so the demo
exercises the same files and the same reader as a live run. The challenges, flags
and commands are invented, and the pages label them as demo data.
"""

from __future__ import annotations

import atexit
import json
import os
import random
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from backend.fleet import Fleet
from backend.prompts import ChallengeMeta
from backend.tracing import SolverTracer, log_coordinator, write_board

OPUS_MED = "claude-sdk/claude-opus-4-6/medium"
OPUS_MAX = "claude-sdk/claude-opus-4-6/max"
GPT = "codex/gpt-5.4"
GPT_MINI = "codex/gpt-5.4-mini"
CODEX = "codex/gpt-5.3-codex"
DEEPSEEK = "deepseek/deepseek-chat"

# name, category, points, what it asks
BOARD = [
    ("Tide Table", "crypto", 100, "Repeating-key XOR over a harbour log."),
    ("Common Modulus", "crypto", 250, "Two ciphertexts, one modulus, two exponents."),
    ("Lattice Work", "crypto", 450, "Biased ECDSA nonces. Forty signatures provided."),
    ("Dead Reckoning", "forensics", 200, "Recover the route from a corrupted GPS capture."),
    ("Bilge Dump", "forensics", 300, "A memory image from a machine that was wiped in a hurry."),
    ("Semaphore", "misc", 100, "A video of someone waving their arms about."),
    ("Escape Hatch", "misc", 350, "A Python jail with very few builtins left."),
    ("Heap Harbour", "pwn", 400, "Use after free in a berth booking service."),
    ("Stack Overboard", "pwn", 150, "No canary, no PIE, one gets()."),
    ("Kernel Panic Room", "pwn", 500, "A driver with a race in its ioctl handler."),
    ("Clockwork", "rev", 300, "A virtual machine that only runs at noon."),
    ("Stripped Bare", "rev", 200, "A stripped Go binary that checks a licence key."),
    ("Cookie Jar", "web", 150, "Sessions are signed. The key is not very secret."),
    ("Template Trouble", "web", 300, "The greeting page renders whatever you ask it to."),
]

# What the simulated agents run, and what they get back.
COMMANDS = {
    "crypto": [
        ("cat /challenge/distfiles/chall.py", "from secret import FLAG, d\nn, g = curve.order, curve.G\nfor m in messages:\n    k = nonce(m) >> 8\n    print(sign(m, d, k))"),
        ("xxd /challenge/distfiles/output.txt | head -4", "00000000: 7b22 7222 3a20 2234 6631 6133 6332 2e2e  {\"r\": \"4f1a3c2..\n00000010: 222c 2022 7322 3a20 2261 3037 6239 2e2e  \", \"s\": \"a07b9.."),
        ("python3 factor.py --n modulus.txt", "checked factordb: no result\nfermat: no luck after 100000 rounds"),
        ("sage -python lattice.sage --sigs 40", "building basis 42x42\nLLL done in 1.8s\nbest candidate fails on 3 of 40 signatures"),
        ("python3 xor_brute.py --keylen 2-24", "keylen 7   score 0.071\nkeylen 14  score 0.069\nkeylen 5   score 0.041"),
    ],
    "forensics": [
        ("file /challenge/distfiles/*", "capture.bin: data\nmemory.raw:  Windows Event Trace Log"),
        ("vol -f memory.raw windows.pslist", "PID   PPID  ImageFileName\n4     0     System\n3184  892   svch0st.exe\n3320  3184  cmd.exe"),
        ("binwalk -e capture.bin", "DECIMAL   DESCRIPTION\n512       gzip compressed data, from Unix\n88064     PNG image, 640 x 480"),
        ("tshark -r capture.pcap -Y http -T fields -e http.file_data", "id=3184&chunk=01&data=UEsDBBQA\nid=3184&chunk=02&data=AAgIAKx1"),
        ("strings -n 12 memory.raw | grep -i flag", "flagUpdateRequired\nSetupFlagsInternal"),
    ],
    "misc": [
        ("ffmpeg -i wave.mp4 -vf fps=4 frames/%04d.png", "frame=  212 fps= 98 size=N/A time=00:00:53.00"),
        ("python3 jail_probe.py", "blocked: import, open, eval, exec\nallowed: type, getattr, print"),
        ("python3 -c 'print(().__class__.__bases__)'", "(<class 'object'>,)"),
        ("nc host.docker.internal 31337 < payload.txt", ">>> no underscores allowed"),
    ],
    "pwn": [
        ("checksec --file=/challenge/distfiles/chall", "RELRO: Full   Canary: found   NX: enabled   PIE: enabled"),
        ("ROPgadget --binary chall | grep 'pop rdi'", "0x00000000000015c3 : pop rdi ; ret"),
        ("gdb -batch -ex 'info functions' chall", "0x0000000000001249  book_berth\n0x0000000000001330  cancel_berth\n0x00000000000013f8  rename_ship"),
        ("python3 exploit.py REMOTE", "[+] Opening connection to host.docker.internal on port 9001: Done\n[*] leak: 0x7f3a2c1e5ce0\n[-] Got EOF while reading"),
        ("one_gadget libc.so.6", "0xebc81 execve(\"/bin/sh\", r10, [rbp-0x70])\n0xebc85 execve(\"/bin/sh\", r10, rdx)"),
    ],
    "rev": [
        ("r2 -A -q -c 'afl' chall", "0x00001180  main\n0x000012c0  fcn.vm_step\n0x00001a40  fcn.check"),
        ("objdump -d chall | sed -n '/vm_step/,/ret/p'", "12c0: movzx eax, BYTE PTR [rdi+rsi]\n12c4: cmp   al, 0x0e\n12c6: ja    1a30"),
        ("python3 emulate_vm.py --trace", "pc=0x31 op=0b acc=5e\npc=0x33 op=0b acc=c1\npc=0x35 op=0d halt"),
        ("ltrace ./chall AAAA", "strlen(\"AAAA\") = 4\nputs(\"Not at this hour.\")"),
        ("python3 angr_solve.py", "active: 41  deadended: 1288\nno path reaches the success block yet"),
    ],
    "web": [
        ("curl -si http://host.docker.internal:8080/", "HTTP/1.1 200 OK\nServer: Werkzeug/3.0.1 Python/3.12.1\nSet-Cookie: session=eyJ1c2VyIjoiZ3Vlc3QifQ"),
        ("ffuf -w common.txt -u http://host.docker.internal:8080/FUZZ", "hello    [Status: 200, Size: 412]\nadmin    [Status: 403, Size: 21]"),
        ("flask-unsign --unsign --cookie session.txt", "[*] Session decodes to: {'user': 'guest'}\n[*] No secret key found in 14,000 attempts"),
        ("python3 ssti.py --url http://host.docker.internal:8080/hello", "{{7*7}} -> 49\n{{config}} -> blocked by filter"),
    ],
}

# Notes the agents leave each other, in the order they would work them out.
FINDINGS = {
    "crypto": ["Every nonce is shifted right by 8 bits before signing, so the top byte is always zero.",
               "Forty signatures with 8 known bits each is enough for a hidden number problem.",
               "LLL finds a key that fits 37 of 40 signatures. Three of them look corrupted on purpose.",
               "Fermat and factordb both fail on the modulus. Do not spend more time there."],
    "forensics": ["The deleted process is svch0st.exe, PID 3184. Its heap still holds a base64 blob.",
                  "The blob starts with PK, so it is a zip. It is split over 61 HTTP requests.",
                  "The zip has a password. The clipboard dump holds one candidate: low-tide-1987.",
                  "The PNG inside capture.bin is a decoy. It says so in its metadata."],
    "misc": ["Underscores are filtered, but getattr with a joined string gets around that.",
             "Subclasses of object still reach os through warnings.catch_warnings."],
    "pwn": ["cancel_berth frees the slot but keeps the name pointer. That is a use after free.",
            "Reusing a freed slot gives an arbitrary read, so libc can be leaked.",
            "The libc is 2.35. No malloc hooks, so aim for the exit handlers or a stack write.",
            "rename_ship checks the length after the copy. Eight bytes past the end is safe to write.",
            "The remote closes the connection after 30 seconds. The exploit has to fit in one go."],
    "rev": ["The binary is a small virtual machine with 14 opcodes.",
            "Opcode 0x0b compares the input against a rolling checksum, one byte at a time.",
            "The checksum depends on the hour from localtime. It must be 12, or every byte fails.",
            "angr runs out of memory on the loop. Tracing the machine by hand is faster."],
    "web": ["The name field is rendered by Jinja2. {{7*7}} comes back as 49, so this is template injection.",
            "The filter blocks the word config and all dots. Brackets and attr() both pass.",
            "The session cookie is signed, and the key is not in any common wordlist."],
}


NOTES_TOLD: dict[str, int] = {}


@dataclass
class Bot:
    """One simulated agent, driven step by step through a real tracer."""

    challenge: str
    spec: str
    swarm: str
    logs: str
    rng: random.Random
    clock: float
    takes_over: str = ""
    step: int = 0
    tokens: list[int] = field(default_factory=lambda: [0, 0])
    cost: float = 0.0
    tries: int = 0
    done: bool = False
    last: tuple[str, str] = ("", "")
    next_at: float = 0.0
    won: str = ""
    waiting_on: float = 0.0

    def __post_init__(self) -> None:
        _, self.category, value, _ = next(b for b in BOARD if b[0] == self.challenge)
        self.tracer = SolverTracer(self.challenge, self.spec, log_dir=self.logs, opened=self.clock)
        self.say("swarm", id=self.swarm, takes_over=self.takes_over)
        self.clock += self.rng.uniform(3, 9)
        meta = ChallengeMeta(name=self.challenge, category=self.category, value=value)
        self.say("start", challenge=meta.name, model=self.spec.split("/")[1], category=meta.category, value=meta.value)

    def say(self, kind: str, **fields) -> None:
        self.tracer.event(kind, **{"ts": self.clock, **fields})

    def work(self, finish_call: bool = True) -> None:
        if self.waiting_on and self.last[1]:
            self.tracer.event("tool_result", ts=min(self.clock, self.waiting_on + self.rng.uniform(0.4, 3)),
                              tool="Bash", result=self.last[1], step=self.step)
        self.waiting_on = 0.0 if finish_call else self.clock
        self.step += 1
        choices = [c for c in COMMANDS[self.category] if c != self.last]
        self.last = choices[min(self.step - 1, len(choices) - 1)] if self.step < 4 else self.rng.choice(choices)
        self.say("tool_call", tool="Bash", args=json.dumps({"command": self.last[0]}), step=self.step)
        if finish_call:
            self.clock += self.rng.uniform(0.4, 9)
            self.say("tool_result", tool="Bash", result=self.last[1], step=self.step)
            self.clock += self.rng.uniform(2, 22)
        self.spend()

    def spend(self) -> None:
        used = [self.rng.randint(4_000, 26_000), self.rng.randint(150, 1_400)]
        self.cost += used[0] * 1.2e-6 + used[1] * 2e-5
        self.tokens = [a + b for a, b in zip(self.tokens, used, strict=True)]
        shown = self.tokens if self.spec.startswith("codex/") else used
        self.say("usage", input_tokens=shown[0], output_tokens=shown[1], cache_read_tokens=0, cost_usd=round(self.cost, 4))

    def submit(self, flag: str, display: str) -> None:
        self.step += 1
        self.say("tool_call", tool="submit_flag", args=json.dumps({"flag": flag}), step=self.step)
        self.clock += self.rng.uniform(0.3, 1.5)
        self.tracer._write({"ts": self.clock, "type": "submission", "flag": flag, "step": self.step,
                            "verdict": "accepted" if display.startswith("CORRECT") else "rejected", "display": display})
        self.say("tool_result", tool="submit_flag", result=display, step=self.step)

    def win(self, flag: str) -> None:
        self.won = flag
        self.submit(flag, f'CORRECT: "{flag}" accepted.')
        self.say("finish", status="flag_found", flag=flag, confirmed=True, cost_usd=round(self.cost, 4))
        self.end()

    def give_up(self, wait: float) -> None:
        self.tries += 1
        self.say("finish", status="gave_up", flag=None, confirmed=False, cost_usd=round(self.cost, 4))
        told = NOTES_TOLD.get(self.challenge, 0)
        if told < len(FINDINGS[self.category]):
            self.say("finding", text=FINDINGS[self.category][told])
            NOTES_TOLD[self.challenge] = told + 1
        self.say("wait", until=self.clock + wait, tries=self.tries)

    def end(self) -> None:
        self.say("stop", step_count=self.step)
        self.done = True


def _flag(name: str, rng: random.Random) -> str:
    words = name.lower().replace(" ", "_").translate(str.maketrans("aeios", "4310" + "5"))
    return f"demo{{{words}_{rng.randrange(16**6):06x}}}"


class Demo:
    def __init__(self, root: Path, seed: int = 7) -> None:
        self.root, self.rng = root, random.Random(seed)
        self.logs = str(root / "logs")
        self.solved: set[str] = set()
        self.live: list[Bot] = []
        self.stop = threading.Event()
        self.t0 = time.time()
        (root / "writeups").mkdir(parents=True)
        for name, category, value, about in BOARD:
            folder = root / "challenges" / name.lower().replace(" ", "-")
            folder.mkdir(parents=True)
            (folder / "metadata.yml").write_text(json.dumps(
                {"name": name, "category": category, "value": value, "description": about}))

    def board(self) -> None:
        write_board([{"name": n, "category": c, "value": v} for n, c, v, _ in BOARD], self.solved, self.logs)

    def swarm(self, name: str, minutes_ago: float, specs: list[str]) -> list[Bot]:
        begin = self.t0 - minutes_ago * 60
        log_coordinator("spawn", self.logs, ts=begin, challenge=name, agents=len(specs))
        swarm = f"demo-{name}"
        return [Bot(name, s, swarm, self.logs, self.rng, begin + i * 1.5) for i, s in enumerate(specs)]

    def solve(self, name: str, ago: float, lasts: float, specs: list[str], winner: int, wrong: str = "") -> None:
        bots = self.swarm(name, ago, specs)
        end = self.t0 - (ago - lasts) * 60
        for i, bot in enumerate(bots):
            tried = False
            while bot.clock < end - 25:
                bot.work()
                if wrong and i == (winner + 1) % len(bots) and bot.clock > end - 120 and not tried:
                    bot.submit(wrong, f'INCORRECT: "{wrong}" rejected.')
                    tried = True
            bot.clock = end if i == winner else end + 2
            if i == winner:
                bot.win(_flag(name, self.rng))
            else:
                bot.say("finish", status="cancelled", flag=None, confirmed=False, cost_usd=round(bot.cost, 4))
                bot.end()
        self.solved.add(name)
        self.writeup(bots[winner], end)

    def writeup(self, bot: Bot, at: float) -> None:
        """The same layout as backend/writeup.py."""
        path = self.root / "writeups" / f"{bot.challenge.lower().replace(' ', '-')}.md"
        ran = [c for c, _ in COMMANDS[bot.category]]
        path.write_text("\n".join([
            f"# {bot.challenge}", "", f"- Category: {bot.category}", f"- Flag: `{bot.won}`",
            f"- Cost: ${bot.cost:.2f} over {bot.step} steps", "",
            "## Approach", "", " ".join(FINDINGS[bot.category][:2]), "",
            "## Key commands", "", "```bash", *ran[-3:], "```", "",
            "## Timeline", "", *(f"- `Bash` {c}" for c in ran), "- flag confirmed", "- done: flag_found", ""]))
        os.utime(path, (at, at))

    def history(self) -> None:
        everyone = [OPUS_MED, OPUS_MAX, GPT, GPT_MINI, CODEX]
        self.solve("Semaphore", 96, 6, [OPUS_MED, GPT, GPT_MINI], 2)
        self.solve("Tide Table", 94, 4, [OPUS_MED, GPT, GPT_MINI], 0)
        self.solve("Stack Overboard", 88, 11, everyone, 2, wrong="demo{st4ck_0verb04rd}")
        self.solve("Cookie Jar", 74, 9, [OPUS_MED, GPT, CODEX], 1)
        self.solve("Stripped Bare", 62, 19, everyone, 4, wrong="demo{l1c3nc3_k3y}")
        self.solve("Common Modulus", 40, 13, [OPUS_MED, OPUS_MAX, GPT], 1)

        for bot in self.swarm("Kernel Panic Room", 58, [OPUS_MED, GPT_MINI]):
            while bot.clock < self.t0 - 31 * 60:
                bot.work()
            if bot.spec == GPT_MINI:
                bot.say("error", error="Context window full")
                bot.say("finish", status="error", flag=None, confirmed=False, cost_usd=round(bot.cost, 4))
            else:
                bot.give_up(60)
            bot.end()

        for name, ago, specs in (
            ("Heap Harbour", 27, everyone),
            ("Template Trouble", 16, [OPUS_MED, GPT, CODEX]),
            ("Bilge Dump", 11, [OPUS_MED, OPUS_MAX, GPT]),
            ("Clockwork", 6, [OPUS_MAX, GPT, GPT_MINI]),
        ):
            for i, bot in enumerate(self.swarm(name, ago, specs)):
                refuses = name == "Heap Harbour" and i == 0
                until = self.t0 - (9 * 60 if refuses else 4)
                while bot.clock < until - 12:
                    bot.work()
                    if self.rng.random() < 0.03:
                        bot.give_up(self.rng.uniform(20, 40))
                        bot.clock += 40
                        bot.say("bump", insights="Notes from the other agents.")
                if refuses:
                    bot.say("refusal_detected", step=bot.step)
                    bot.say("finish", status="refusal", flag=None, confirmed=False, cost_usd=round(bot.cost, 4))
                    bot.say("handoff", to=DEEPSEEK, reason="refusal")
                    bot.end()
                    heir = Bot(name, DEEPSEEK, bot.swarm, self.logs, self.rng, bot.clock + 1, takes_over=bot.spec)
                    while heir.clock < self.t0 - 12:
                        heir.work()
                    bot = heir
                bot.clock = min(bot.clock, self.t0 - 1)
                if (name, bot.spec) in (("Heap Harbour", GPT_MINI), ("Bilge Dump", GPT)):
                    pause = self.rng.uniform(60, 110)  # start with two agents on a cooldown
                    bot.give_up(pause)
                    bot.next_at = self.t0 + pause
                self.live.append(bot)
        self.board()

    def run(self) -> None:
        """Keep the live agents moving: steps, waits, a wrong flag, a solve, a new swarm."""
        solve_at = {"Template Trouble": self.t0 + 45, "Bilge Dump": self.t0 + 150, "Clockwork": self.t0 + 300}
        queue = ["Dead Reckoning", "Escape Hatch", "Lattice Work"]
        while not self.stop.wait(0.5):
            now = time.time()
            for bot in [b for b in self.live if now >= b.next_at]:
                bot.clock = now
                if bot.next_at and self.rng.random() < 0.03 and bot.tries < 3:
                    pause = self.rng.uniform(25, 60)
                    bot.give_up(pause)
                    bot.next_at = now + pause
                    continue
                bot.work(finish_call=False)
                bot.next_at = now + self.rng.uniform(3, 14)
            for name, at in list(solve_at.items()):
                if now < at:
                    continue
                del solve_at[name]
                team = [b for b in self.live if b.challenge == name]
                for i, bot in enumerate(team):
                    bot.clock = now
                    if i == 1:
                        bot.win(_flag(name, self.rng))
                        self.writeup(bot, now)
                    else:
                        bot.say("finish", status="cancelled", flag=None, confirmed=False, cost_usd=round(bot.cost, 4))
                        bot.end()
                self.live = [b for b in self.live if not b.done]
                self.solved.add(name)
                self.board()
                if queue:
                    log_coordinator("spawn", self.logs, challenge=queue[0], agents=3)
                    joined = [Bot(queue[0], s, f"demo-{queue[0]}", self.logs, self.rng, now) for s in (OPUS_MED, OPUS_MAX, GPT)]
                    for bot in joined:
                        bot.next_at = bot.clock + 1
                    self.live += joined
                    queue.pop(0)


def start_demo() -> Fleet:
    root = Path(tempfile.mkdtemp(prefix="ctf-dash-demo-"))
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    demo = Demo(root)
    demo.history()
    threading.Thread(target=demo.run, daemon=True, name="demo").start()
    return Fleet(root / "logs", root / "challenges", root / "writeups")
