"""Agent setups (config/setups.toml) and the credentials each one needs."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

from . import ROOT

SETUPS_PATH = ROOT / "config" / "setups.toml"
ENV_PATH = ROOT / ".env"

# Hosts each provider's container may reach through the allowlist proxy.
ALLOWED_HOSTS = {
    "openai": ["openai.com", ".openai.com", "chatgpt.com", ".chatgpt.com"],
    "anthropic": ["api.anthropic.com"],
    "deepseek": ["api.deepseek.com"],
    "deepinfra": ["api.deepinfra.com"],
}


@dataclass(frozen=True)
class Setup:
    name: str
    harness: str
    model: str
    effort: str
    provider: str
    timeout_minutes: int


DEFAULT_IMAGE = "reassess-sandbox:latest"


def _read() -> dict[str, dict]:
    return tomllib.loads(SETUPS_PATH.read_text())


def load_setups() -> dict[str, Setup]:
    # The optional settings (image, instructions, templates, nmr_data) are kept
    # out of Setup, which holds the core settings recorded in each run.json.
    # Settings Setup does not know are ignored, so that adding new ones to the
    # file cannot break an orchestrator that is already running.
    known = {f.name for f in fields(Setup)} - {"name"}
    return {name: Setup(name=name, **{k: v for k, v in values.items() if k in known})
            for name, values in _read().items()}


# Optional per-setup settings, used by the ablations:
#   image         sandbox image (default: the shared image)
#   instructions  standing-instructions file in prompts/ (default: instructions.md)
#   templates     task template per condition, replacing the default ones
#   nmr_data      "1d" to withhold HSQC, HMBC and COSY correlations; "13c" or "1h" to
#                 give one nucleus only (no 2D data); "noisy" or "very_noisy" to perturb
#                 the shifts and drop peaks (prompts.noisy)
OPTIONAL = ("image", "instructions", "templates", "nmr_data")


def setup_options(name: str) -> dict:
    return {k: v for k, v in _read().get(name, {}).items() if k in OPTIONAL}


def image_for(setup: Setup) -> str:
    """Sandbox image for a setup: the shared image unless the setup names its own."""
    return _read().get(setup.name, {}).get("image", DEFAULT_IMAGE)


def instructions_for(setup: Setup) -> str:
    """Standing-instructions file for a setup: prompts/instructions.md unless it names its own."""
    return _read().get(setup.name, {}).get("instructions", "instructions.md")


def load_env() -> dict[str, str]:
    """Credentials from the process environment, falling back to .env."""
    values: dict[str, str] = {}
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, _, value = line.removeprefix("export ").partition("=")
            values[name.strip()] = value.strip().strip("'\"")
    for name in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "DEEPSEEK_API_KEY", "DEEPINFRA_API_KEY",
                 "CODEX_AUTH_JSON"):
        if os.environ.get(name):
            values[name] = os.environ[name]
    return values


def codex_auth_path(env: dict[str, str]) -> Path:
    return Path(env.get("CODEX_AUTH_JSON", "~/.codex/auth.json")).expanduser()


def check_credentials(setup: Setup, env: dict[str, str]) -> str | None:
    """Return a description of what is missing, or None."""
    if setup.provider == "anthropic":
        if not (env.get("CLAUDE_CODE_OAUTH_TOKEN") or env.get("ANTHROPIC_API_KEY")):
            return "set CLAUDE_CODE_OAUTH_TOKEN (from `claude setup-token`) or ANTHROPIC_API_KEY in .env"
    elif setup.provider == "openai":
        if not codex_auth_path(env).exists():
            return f"Codex credentials not found at {codex_auth_path(env)}; run `codex login`"
    elif setup.provider == "deepseek":
        if not env.get("DEEPSEEK_API_KEY"):
            return "set DEEPSEEK_API_KEY in .env"
    elif setup.provider == "deepinfra":
        if not env.get("DEEPINFRA_API_KEY"):
            return "set DEEPINFRA_API_KEY in .env"
    return None
