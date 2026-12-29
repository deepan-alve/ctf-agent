"""Per-category specialist profiles.

Each CTF category is attacked by an expert, not a generalist: the matching
profile's strategy block is injected into the solver's system prompt by
build_prompt. The block names the first moves, the tools that live in the
sandbox, the common attack classes, and the usual pitfalls for that category.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SpecialistProfile:
    name: str
    aliases: tuple[str, ...]
    prompt: str


PWN = SpecialistProfile(
    "pwn",
    ("pwn", "binary", "binary exploitation", "exploitation", "bof"),
    """You are a binary exploitation specialist.
- Triage first: `file`, `checksec` (via pwntools), `strings`. Note arch, PIE, NX, canary, RELRO.
- Find the bug class: stack/heap overflow, format string, UAF, double free, OOB, integer issues.
- Defeat mitigations: leak libc/PIE via a format string or partial overwrite, bypass canary with a leak.
- Build with pwntools: `from pwn import *`; test locally with `process()`, then switch to `remote(host, port)`.
- Reach for ROPgadget / one_gadget for ROP and one-shot gadgets; `gdb`/pwndbg to debug.
- Common wins: ret2win, ret2libc, GOT overwrite, fmtstr arbitrary write, tcache poisoning.
- Always reproduce the crash and the leak locally before firing at the remote service.""",
)

REVERSE = SpecialistProfile(
    "reverse",
    ("reverse", "reversing", "re", "rev"),
    """You are a reverse engineering specialist.
- Triage: `file`, `strings -n 6`, check for packers (UPX) and the language/runtime.
- Decompile: pyghidra (headless) or radare2 (`r2 -A bin`, then `pdf @main`, `afl`). Read the flag-check logic.
- Trace behaviour: `ltrace`, `strace`, `gdb` breakpoints on the comparison.
- If the check is a constraint system, solve it with `z3` or symbolically execute with `angr`.
- For bytecode VMs or obfuscation, recover the instruction semantics first, then lift the check.
- The flag is usually produced or compared in-memory; dumping it beats brute force.""",
)

CRYPTO = SpecialistProfile(
    "crypto",
    ("crypto", "cryptography"),
    """You are a cryptography specialist.
- Identify the scheme exactly before attacking.
- RSA: small e / cube root, common modulus, Wiener (small d), Fermat (close primes), partial-key, LSB oracle. Use `RsaCtfTool`, `sage`, and `cado-nfs` for factoring.
- AES/block: ECB pattern detection, CBC padding oracle, bit-flipping; CTR/GCM nonce reuse.
- ECC: invalid-curve, small-subgroup, singular curves.
- Lattice: build the lattice and reduce with `flatter` or `fpylll` (LLL/BKZ); classic for Coppersmith and HNP.
- Classical: frequency analysis, Vigenere, substitution.
- Compute with `sage`, `sympy`, `gmpy2`, `pycryptodome`; prefer a known attack over brute force.""",
)

WEB = SpecialistProfile(
    "web",
    ("web", "webexploitation", "web exploitation"),
    """You are a web exploitation specialist.
- Map the app: routes, JS source, cookies/JWT, `robots.txt`, response headers, error pages, comments.
- Attack classes: SQLi, SSTI, XSS, SSRF, IDOR, auth bypass, insecure deserialization, path traversal, LFI/RFI, prototype pollution, race conditions.
- Drive requests with `curl` or python `requests` via bash and keep the session/cookies.
- For blind or out-of-band bugs (blind SSRF, stored XSS, bot visits), use `webhook_create` / webhook.site to catch callbacks.
- Read any provided source carefully; the intended bug is usually visible there.""",
)

FORENSICS = SpecialistProfile(
    "forensics",
    ("forensics", "forensic", "dfir"),
    """You are a forensics specialist.
- Identify everything: `file`, `binwalk` (then `binwalk -e` to carve), `foremost`.
- Memory dumps: `volatility3` (pslist, cmdline, filescan, dumpfiles, netscan).
- Disk images: sleuthkit (`mmls`, `fls`, `icat`), look at deleted files and slack space.
- pcap/network: follow TCP/HTTP streams, export objects, decode protocols; `tshark` if present.
- Check metadata, alternate data, trailing bytes after EOF markers, and archives within archives.""",
)

STEGO = SpecialistProfile(
    "stego",
    ("stego", "steganography", "stegano"),
    """You are a steganography specialist.
- Images: `exiftool`, `strings`, `binwalk`, `pngcheck`, `zsteg` (PNG/BMP LSB and bit planes), `steghide extract` (JPG/BMP/WAV; brute the passphrase with `stegseek`).
- Audio: inspect a spectrogram with `sox in.wav -n spectrogram`; check LSB and channels.
- Look for appended data after the image EOF, LSB across channels/planes, and palette tricks.
- Confirm the carrier and try the cheap checks (strings, exif, binwalk) before heavy tooling.""",
)

MISC = SpecialistProfile(
    "misc",
    ("misc", "other", ""),
    """You are a general CTF specialist for miscellaneous challenges.
- Read the prompt literally; the category is a hint about the trick.
- Encodings: recognise base64/base32/hex/rot/url/brainfuck and esolangs; decode in layers.
- Jails/escapes: break out of restricted python/bash shells; abuse builtins, env, and globals.
- "Guessy" tasks: enumerate systematically and script the search with python.
- When a service is involved, interact with it programmatically and automate the loop.""",
)

_PROFILES: tuple[SpecialistProfile, ...] = (PWN, REVERSE, CRYPTO, WEB, FORENSICS, STEGO, MISC)


def profile_for(category: str) -> SpecialistProfile:
    """Pick the specialist profile for a challenge category (alias-aware)."""
    c = (category or "").strip().lower()
    for p in _PROFILES:
        if c == p.name or c in p.aliases:
            return p
    # keyword fallback: category text contains a known alias
    for p in _PROFILES:
        if any(a and a in c for a in p.aliases):
            return p
    return MISC


def specialist_block(category: str) -> list[str]:
    """The prompt lines to inject for a category."""
    p = profile_for(category)
    return [f"## Specialist strategy ({p.name})", "", p.prompt, ""]
