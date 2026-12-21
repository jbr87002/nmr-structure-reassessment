"""Docker image, networks and proxies.

For each provider there is an internal Docker network (no route out) and a
proxy container that joins both that network and the default bridge. The proxy
is reachable inside the network as ``proxy`` and tunnels only to the provider's
hosts (setups.ALLOWED_HOSTS).
"""

from __future__ import annotations

import subprocess

from . import ROOT
from .harness import IMAGE, PROXY_PORT, RELAY_CAP, RELAY_PORT, network_name, proxy_name
from .setups import ALLOWED_HOSTS


def _docker(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check)


def build() -> None:
    subprocess.run(["docker", "buildx", "build", "--load", "-t", IMAGE, str(ROOT / "sandbox")], check=True)


def up(providers: list[str] | None = None) -> None:
    for provider in providers or list(ALLOWED_HOSTS):
        network, proxy = network_name(provider), proxy_name(provider)
        if _docker("network", "inspect", network, check=False).returncode != 0:
            _docker("network", "create", "--internal", network)
        if _docker("container", "inspect", proxy, check=False).returncode == 0:
            _docker("rm", "-f", proxy)
        _docker("run", "-d", "--name", proxy, "--restart", "unless-stopped",
                "-e", "ALLOW=" + ",".join(ALLOWED_HOSTS[provider]),
                IMAGE, "python3", "/opt/allow_proxy.py", str(PROXY_PORT))
        _docker("network", "connect", "--alias", "proxy", network, proxy)
        print(f"{provider}: network {network}, proxy {proxy} allows {', '.join(ALLOWED_HOSTS[provider])}")
        if provider == "deepinfra":
            relay = f"reassess-relay-{provider}"
            _docker("rm", "-f", relay, check=False)
            _docker("run", "-d", "--name", relay, "--restart", "unless-stopped",
                    "-e", f"UPSTREAM={ALLOWED_HOSTS[provider][0]}", "-e", f"CAP={RELAY_CAP}",
                    "-v", f"{ROOT / 'sandbox' / 'cap_relay.py'}:/opt/cap_relay.py:ro",
                    IMAGE, "python3", "/opt/cap_relay.py", str(RELAY_PORT))
            _docker("network", "connect", "--alias", "relay", network, relay)
            print(f"{provider}: relay {relay} caps max_output_tokens at {RELAY_CAP}")


def down() -> None:
    for provider in ALLOWED_HOSTS:
        _docker("rm", "-f", proxy_name(provider), check=False)
        _docker("rm", "-f", f"reassess-relay-{provider}", check=False)
        _docker("network", "rm", network_name(provider), check=False)


def check_isolation(provider: str) -> dict[str, bool]:
    """From inside the provider network: can we reach its API, another host, or anything directly?"""
    probe = ("import urllib.request,urllib.error,sys\n"
             "try:\n urllib.request.urlopen(sys.argv[1], timeout=15); print('reachable')\n"
             "except urllib.error.HTTPError: print('reachable')\n"
             "except Exception as e: print('unreachable', e)\n")
    api_host = next(h for h in ALLOWED_HOSTS[provider] if not h.startswith("."))
    checks = {
        "api via proxy": (f"https://{api_host}/", True),
        "other host via proxy": ("https://www.google.com/", True),
        "any host directly": ("https://pypi.org/", False),
    }
    results = {}
    for label, (url, via_proxy) in checks.items():
        env = ["-e", f"HTTPS_PROXY=http://proxy:{PROXY_PORT}"] if via_proxy else []
        output = _docker("run", "--rm", "--network", network_name(provider), *env,
                         IMAGE, "python3", "-c", probe, url, check=False).stdout.strip()
        results[label] = output.startswith("reachable")
    return results
