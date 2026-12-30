"""Intake helper: turn a bare file or folder into a solvable local challenge.

Copies the input into challenges/<slug>/distfiles/ and writes a metadata.yml
with a best-guess category, so you can go straight to:
    ctf-solve --challenge challenges/<slug> --platform local
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import yaml


def _slug(s: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (s or "challenge").lower())
    return re.sub(r"-+", "-", s).strip("-") or "challenge"


def detect_category(path: Path) -> str:
    ext = path.suffix.lower()
    head = b""
    try:
        if path.is_file():
            head = path.read_bytes()[:16]
    except Exception:
        pass
    name = path.name.lower()

    if ext in (".pcap", ".pcapng", ".cap"):
        return "forensics"
    if ext in (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tiff", ".wav"):
        return "stego"
    if ext in (".pem", ".key", ".pub", ".crt") or "rsa" in name or "crypto" in name:
        return "crypto"
    if head[:4] == b"\x7fELF":
        return "pwn"
    if ext in (".exe", ".dll") or head[:2] == b"MZ":
        return "reverse"
    if ext in (".zip", ".tar", ".gz", ".7z", ".img", ".raw", ".vmem", ".mem", ".dmp"):
        return "forensics"
    if ext in (".py", ".c", ".cpp", ".js", ".go", ".java", ".php", ".rb", ".rs"):
        return "reverse"
    return "misc"


def make_challenge(
    source: str,
    name: str | None = None,
    category: str | None = None,
    description: str = "",
    out_root: str = "challenges",
) -> str:
    """Scaffold a local challenge from a file or folder. Returns the challenge dir."""
    src = Path(source).expanduser()
    if not src.exists():
        raise FileNotFoundError(f"source not found: {source}")

    files = [src] if src.is_file() else sorted(p for p in src.rglob("*") if p.is_file())
    if not files:
        raise ValueError(f"no files found under {source}")

    name = name or (src.stem if src.is_file() else src.name)
    ch = Path(out_root) / _slug(name)
    dist = ch / "distfiles"
    dist.mkdir(parents=True, exist_ok=True)

    for f in files:
        try:
            shutil.copy2(f, dist / f.name)
        except Exception:
            pass

    cat = category or detect_category(files[0])
    meta = {
        "name": name,
        "category": cat,
        "value": 0,
        "description": description or f"Imported from {src.name}.",
        "tags": [],
    }
    (ch / "metadata.yml").write_text(yaml.dump(meta, sort_keys=False, allow_unicode=True))
    return str(ch)
