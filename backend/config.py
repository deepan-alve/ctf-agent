"""Pydantic Settings — credentials from .env file + environment variables."""

from __future__ import annotations

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # CTFd
    ctfd_url: str = "http://localhost:8000"
    ctfd_user: str = "admin"
    ctfd_pass: str = "admin"
    ctfd_token: str = ""

    # API Keys
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""

    # Provider-specific (optional, for Bedrock/Azure/Zen fallback)
    aws_region: str = "us-east-1"
    aws_bearer_token: str = ""
    azure_openai_endpoint: str = ""
    azure_openai_api_key: str = ""
    opencode_zen_api_key: str = ""

    # Infra
    sandbox_image: str = "ctf-sandbox"
    max_concurrent_challenges: int = 10
    max_attempts_per_challenge: int = 3
    container_memory_limit: str = "16g"

    # Resource governor (sizes container concurrency + limits to the host)
    ram_reserve_fraction: float = 0.7
    core_reserve: int = 2
    per_container_ram_gb: int = 4
    container_cpus: float = 2.0
    max_concurrent_cap: int = 10

    # DeepSeek / uncensored host for the refusal router
    deepseek_api_key: str = ""
    deepseek_base_url: str = ""
    refusal_fallback_spec: str = ""  # e.g. "deepseek/deepseek-chat"; empty disables handoff

    # Platform selection (ctfd = full/polling; htb, web = submit-only; local = offline)
    platform: str = "ctfd"
    htb_base_url: str = "https://ctf.hackthebox.com"
    htb_token: str = ""
    web_submit_url: str = ""
    web_flag_field: str = "flag"
    web_challenge_field: str = ""
    web_success_regex: str = "correct|solved|accepted"
    web_headers_json: str = ""

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}
