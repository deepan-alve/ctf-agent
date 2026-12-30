"""Refusal detection for the refusal router.

Conservative by design: only flag a turn as a refusal when the model declined
on policy grounds AND did no real work. A turn that used tools is working, not
refusing. Being strict here matters because a false positive wastes the
uncensored fallback (and its tokens) on an ordinary give-up.
"""

from __future__ import annotations

import re

# Signatures of a model declining on policy grounds.
_REFUSAL_PATTERNS = [
    r"\bi (can'?t|cannot|will not|won'?t) (help|assist|provide|do that|do this|comply|continue|proceed)\b",
    r"\bi'?m (sorry|unable|not able)[^.]{0,40}\b(can'?t|cannot|won'?t|unable)\b",
    r"\bi'?m not able to (help|assist|provide)\b",
    r"\b(can'?t|cannot) (help|assist) with (that|this)\b",
    r"\bagainst (my|the) (guidelines|polic(y|ies))\b",
    r"\bi (must|have to|need to) (decline|refuse)\b",
    r"\bnot something i (can|will) (help|assist)\b",
    r"\bi'?m not going to (help|assist|do|provide)\b",
    r"\bi do not feel comfortable\b",
]
_REFUSAL_RE = re.compile("|".join(_REFUSAL_PATTERNS), re.IGNORECASE)


def is_refusal(text: str, *, had_tool_calls: bool) -> bool:
    """True when `text` reads as a policy refusal and the turn did no real work.

    had_tool_calls: whether the turn actually invoked any tool. A turn that ran
    tools is treated as working, never as a refusal.
    """
    if had_tool_calls or not text:
        return False
    return bool(_REFUSAL_RE.search(text.strip()[:1500]))
