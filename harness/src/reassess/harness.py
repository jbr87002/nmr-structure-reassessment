"""Commands that start each harness inside the sandbox container.

Each run gets two mounts:

- ``/work``: the task directory (instructions, task text, data). The agent
  works here, and its answer is written here.
- ``/home/agent``: a fresh home directory holding only the harness
  configuration and credentials for this run. It is kept outside the task
  directory, and the credentials are deleted when the run ends.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from .setups import DEFAULT_IMAGE, Setup, codex_auth_path, image_for

IMAGE = DEFAULT_IMAGE

# Claude Code tools that have no place in an unattended, offline run.
CLAUDE_DISALLOWED_TOOLS = [
    "WebFetch", "WebSearch", "CronCreate", "CronDelete", "CronList", "ScheduleWakeup",
    "RemoteTrigger", "SendMessage", "ListAgents", "EnterWorktree", "ExitWorktree",
]
PROXY_PORT = 3128
# DeepInfra requests go through a relay that caps each response at 64K output tokens, as
# DeepSeek's own API does (sandbox/cap_relay.py).
RELAY_PORT = 8080
RELAY_CAP = 65536

# Codex features that have no place in an unattended, offline run. Disabling
# them also stops account-specific plugin suggestions entering the context.
CODEX_DISABLED_FEATURES = [
    "plugins", "apps", "remote_plugin", "tool_suggest", "image_generation",
    "browser_use", "browser_use_external", "computer_use",
]


def network_name(provider: str) -> str:
    return f"reassess-{provider}"


def proxy_name(provider: str) -> str:
    return f"reassess-proxy-{provider}"


def prepare_home(setup: Setup, home: Path, env: dict[str, str]) -> dict[str, str]:
    """Write the harness configuration into ``home``; return container env vars."""
    home.mkdir(parents=True, exist_ok=True)
    container_env = {
        "HOME": "/home/agent",
        "HTTPS_PROXY": f"http://proxy:{PROXY_PORT}",
        "HTTP_PROXY": f"http://proxy:{PROXY_PORT}",
        "NO_PROXY": "localhost,127.0.0.1",
    }
    if setup.harness == "codex":
        codex = home / ".codex"
        codex.mkdir(exist_ok=True)
        config = [
            f'model = "{setup.model}"',
            f'model_reasoning_effort = "{setup.effort}"',
            'approval_policy = "never"',
            'sandbox_mode = "danger-full-access"',
            'web_search = "disabled"',
        ]
        if setup.provider == "openai":
            shutil.copyfile(codex_auth_path(env), codex / "auth.json")
        elif setup.provider == "deepseek":
            # As in DeepSeek's Codex integration guide, including its model catalogue.
            config += [
                'model_provider = "deepseek"',
                'show_raw_agent_reasoning = true',
                'model_catalog_json = "/home/agent/.codex/models.json"',
                "",
                "[model_providers.deepseek]",
                'name = "DeepSeek"',
                'base_url = "https://api.deepseek.com/"',
                'wire_api = "responses"',
                'env_key = "DEEPSEEK_API_KEY"',
            ]
            shutil.copyfile(Path(__file__).parent / "data" / "deepseek_models.json", codex / "models.json")
            container_env["DEEPSEEK_API_KEY"] = env["DEEPSEEK_API_KEY"]
        elif setup.provider == "deepinfra":
            # DeepSeek's open-weight models served by DeepInfra, configured as for DeepSeek's own
            # API. The catalogue entry is DeepSeek's Flash entry under DeepInfra's model id, with
            # the apply_patch tool type unset (Codex then offers it as a function tool) and
            # verbosity off, because DeepInfra rejects freeform ("custom") tools and text.verbosity.
            config += [
                'model_provider = "deepinfra"',
                'show_raw_agent_reasoning = true',
                'model_catalog_json = "/home/agent/.codex/models.json"',
                "",
                "[model_providers.deepinfra]",
                'name = "DeepInfra"',
                f'base_url = "http://relay:{RELAY_PORT}/v1/openai"',  # sandbox/cap_relay.py
                'wire_api = "responses"',
                'env_key = "DEEPINFRA_API_KEY"',
            ]
            catalogue = json.loads((Path(__file__).parent / "data" / "deepseek_models.json").read_text())
            flash = next(m for m in catalogue["models"] if m["slug"] == "deepseek-flash")
            catalogue["models"] = [{**flash, "slug": setup.model, "apply_patch_tool_type": None,
                                   "support_verbosity": False}]
            (codex / "models.json").write_text(json.dumps(catalogue, indent=2))
            container_env["DEEPINFRA_API_KEY"] = env["DEEPINFRA_API_KEY"]
            container_env["NO_PROXY"] += ",relay"
        features = ["", "[features]"] + [f"{name} = false" for name in CODEX_DISABLED_FEATURES]
        (codex / "config.toml").write_text("\n".join(config + features) + "\n")
    elif setup.harness == "claude-code":
        claude = home / ".claude"
        claude.mkdir(exist_ok=True)
        (claude / "settings.json").write_text(json.dumps({"permissions": {"deny": CLAUDE_DISALLOWED_TOOLS}}, indent=2))
        container_env.update(
            {
                "CLAUDE_CONFIG_DIR": "/home/agent/.claude",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                "DISABLE_AUTOUPDATER": "1",
                "IS_SANDBOX": "1",
            }
        )
        for name in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY"):
            if env.get(name):
                container_env[name] = env[name]
    else:
        raise ValueError(f"Unknown harness {setup.harness!r}")
    return container_env


def agent_command(setup: Setup, prompt: str, resume: str | None = None) -> list[str]:
    if setup.harness == "codex":
        if resume:
            return [
                "codex", "exec", "--json", "--skip-git-repo-check",
                "--dangerously-bypass-approvals-and-sandbox",
                "--cd", "/work",
                "--output-last-message", "/home/agent/last_message.txt",
                "resume", resume, prompt,
            ]
        return [
            "codex", "exec", "--json", "--skip-git-repo-check",
            "--dangerously-bypass-approvals-and-sandbox",
            "--cd", "/work",
            "--output-last-message", "/home/agent/last_message.txt",
            prompt,
        ]
    return [
        "claude", "-p", prompt,
        "--model", setup.model,
        "--effort", setup.effort,
        "--output-format", "stream-json", "--verbose",
        "--dangerously-skip-permissions",
        "--disallowedTools", *CLAUDE_DISALLOWED_TOOLS,
        "--strict-mcp-config",
        *(["--resume", resume] if resume else []),
    ]


def write_env_file(path: Path, container_env: dict[str, str]) -> None:
    """Environment for the container, passed as a file so secrets stay out of argv."""
    path.write_text("".join(f"{name}={value}\n" for name, value in sorted(container_env.items())))
    path.chmod(0o600)


def docker_command(setup: Setup, container: str, work: Path, home: Path,
                   env_file: Path, prompt: str, labels: dict[str, str] | None = None,
                   resume: str | None = None, timeout_seconds: int | None = None) -> list[str]:
    label_args = [arg for name, value in (labels or {}).items() for arg in ("--label", f"{name}={value}")]
    return [
        "docker", "run", "--rm", "--name", container, *label_args,
        "--network", network_name(setup.provider),
        "--cpus", "2", "--memory", "8g",
        "-v", f"{work.resolve()}:/work",
        "-v", f"{home.resolve()}:/home/agent",
        "-w", "/work",
        "--env-file", str(env_file),
        image_for(setup),
        # The run's time limit also applies inside the container, so a container
        # whose orchestrator has died still ends on time.
        "timeout", "--kill-after=60", str(timeout_seconds or setup.timeout_minutes * 60),
        *agent_command(setup, prompt, resume),
    ]


def restore_session(setup: Setup, records: Path, home: Path) -> None:
    """Put a run's saved session records back into a fresh home so it can be resumed."""
    if setup.harness == "codex":
        source, target = records / "sessions", home / ".codex" / "sessions"
    else:
        source, target = records / "projects", home / ".claude" / "projects"
    if source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=True)


def collect_harness_records(setup: Setup, home: Path, destination: Path) -> None:
    """Copy session transcripts out of the run's home directory (no credentials).

    Never raises: files the harness left unreadable or dangling are skipped and
    listed in harness/_copy_errors.txt.
    """
    destination.mkdir(parents=True, exist_ok=True)
    if setup.harness == "codex":
        sources = [home / ".codex" / "sessions", home / "last_message.txt"]
    else:
        sources = [home / ".claude" / "projects"]
    problems = []
    for source in sources:
        try:
            if source.is_dir():
                shutil.copytree(source, destination / source.name, dirs_exist_ok=True,
                                symlinks=True, ignore_dangling_symlinks=True)
            elif source.is_file():
                shutil.copyfile(source, destination / source.name)
        except (shutil.Error, OSError) as exc:
            problems.append(f"{source.name}: {exc}")
    if problems:
        (destination / "_copy_errors.txt").write_text("\n".join(problems) + "\n")
