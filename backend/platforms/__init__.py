"""Platform adapters and a factory to pick one from settings."""

from __future__ import annotations

from backend.platforms.base import Platform, SubmitResult

__all__ = ["Platform", "SubmitResult", "get_platform"]


def get_platform(settings) -> Platform:
    """Build the platform adapter named by settings.platform (default ctfd)."""
    kind = (getattr(settings, "platform", "ctfd") or "ctfd").lower()

    if kind == "ctfd":
        from backend.ctfd import CTFdClient

        return CTFdClient(
            base_url=settings.ctfd_url,
            token=settings.ctfd_token,
            username=settings.ctfd_user,
            password=settings.ctfd_pass,
        )
    if kind == "htb":
        from backend.platforms.htb import HTBPlatform

        return HTBPlatform(
            base_url=getattr(settings, "htb_base_url", ""),
            token=getattr(settings, "htb_token", ""),
        )
    if kind == "web":
        from backend.platforms.web import GenericWebPlatform

        return GenericWebPlatform(
            submit_url=getattr(settings, "web_submit_url", ""),
            flag_field=getattr(settings, "web_flag_field", "flag"),
            challenge_field=getattr(settings, "web_challenge_field", ""),
            success_regex=getattr(settings, "web_success_regex", "correct|solved|accepted"),
            headers_json=getattr(settings, "web_headers_json", ""),
        )
    if kind == "local":
        from backend.platforms.local import LocalPlatform

        return LocalPlatform(challenges_root=getattr(settings, "challenges_root", "challenges"))

    raise ValueError(f"Unknown platform: {kind!r} (use ctfd, htb, web or local)")
