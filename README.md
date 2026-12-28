<div align="center">

<img src="docs/res/tunnel.svg" width="100%" alt="A terminal sends pulses of light through a tunnel toward a city at dusk.">

# Flaredantic

### Localhost, meet the internet.

[![PyPI version](https://badge.fury.io/py/flaredantic.svg)](https://badge.fury.io/py/flaredantic)
[![Python Versions](https://img.shields.io/badge/python-3.9%20%7C%203.10%20%7C%203.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue.svg)](https://pypi.org/project/flaredantic/)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)
[![Total Downloads](https://pepy.tech/badge/flaredantic)](https://pepy.tech/project/flaredantic)
[![Monthly Downloads](https://pepy.tech/badge/flaredantic/month)](https://pepy.tech/project/flaredantic)

Flaredantic gives a port of your computer a public URL: from the command line, from Python, or from an AI agent. It takes care of the tunnel programs of Cloudflare, Pinggy, bore, localhost.run, Serveo, Microsoft Dev Tunnels and Tailscale Funnel, making it a user-friendly alternative to ngrok, localtunnel, and similar tools.

</div>

## 🌟 Features

- 🔌 Zero-configuration tunnels, no account needed
- 🔒 Secure HTTPS endpoints
- 🌐 HTTP, HTTPS, TCP and TLS
- 🔄 Multiple tunnel providers (Cloudflare, Pinggy, bore, localhost.run, Serveo, Microsoft Dev Tunnels, Tailscale Funnel)
- 💻 Command-line interface (CLI) with tunnels in the background
- 🤖 [Agent Skill](#-ai-agents), JSON output and clear exit codes for AI agents and scripts
- 🚀 Easy-to-use Python API, with context managers and async support
- 📦 Automatic binary management
- 🎯 Cross-platform support (Windows, macOS, Linux)
- 📱 Android support via Termux
- 📊 Notifications for frontends, e.g. about the download progress
- 📝 Detailed logging with verbose mode

## 🎯 Why Flaredantic?

While tools like ngrok are great, Flaredantic offers several advantages:
- Free tunnels, most of them without an account
- One command and one API for all providers. If one of them is down, use another
- Links that work when you get them, or a warning if that takes a moment longer
- Tunnels that end with your program, after a time you set, or with `flare stop`

> ⚠️ **Warning:** Exposing local services to the internet can be a security risk. Anyone who has the URL can use them. Never expose sensitive or unprotected endpoints. Use at your own risk.

## 🚀 Installation

```bash
pip install flaredantic
```

After installation, you can use either the CLI command `flare` or the Python API.

## 📖 Quick Start

```bash
# Give a local web server a public URL
flare start 8080

# See what is running
flare list

# Stop it
flare stop 8080
```

`flare start` prints the URL as soon as it works. The tunnel stays open in the background, also after you close the terminal, until you stop it or its `--ttl` is over. If there is one for the port already, you get its URL right away.

### Commands

| Command | Description |
|---------|-------------|
| `flare start PORT` | Start a tunnel and print its URL, or print the URL of the one that is running |
| `flare stop TARGET...` | Stop tunnels, given by name, URL or port (all tunnels to it). `flare stop --all` stops all of them |
| `flare list` | Show the running tunnels |
| `flare status TARGET` | Show how a tunnel is doing, why it has ended, or that the local server is gone |
| `flare logs TARGET` | Show the log of a tunnel |
| `flare providers` | Show the providers and what they can do |

Options of `flare start`:

| Option | Description |
|--------|-------------|
| `--protocol` | What the local port speaks: `http` (default), `https`, `tcp` or `tls`, see below |
| `--provider` | One of the [providers](#-providers) (default: the best one for the protocol) |
| `--ttl` | Stop the tunnel after this time, e.g. `90s`, `15m`, `2h` or `1d` |
| `--name` | Name for the tunnel, to use with the other commands (default: `PROVIDER-PORT`) |
| `-o KEY=VALUE` | An [option of the provider](#all-providers), e.g. `-o hostname=my-app` |
| `-w`, `--wait` | Wait while you open the links to log in, see [below](#logging-in) |
| `-f`, `--foreground` | Run until Ctrl+C instead, e.g. in a container |
| `-t`, `--timeout` | How many seconds starting may take, without downloads (default: 30) |
| `-v`, `--verbose` | Show detailed progress |
| `--json` | Print a JSON object, also for errors |

### Protocols

| Protocol | Local service | Public address |
|----------|---------------|----------------|
| `http` | A web server | `https://...` |
| `https` | A web server that uses HTTPS itself. Its certificate can be self-signed | `https://...` |
| `tcp` | Any other TCP service, e.g. SSH, a database or a game server | `host:port` |
| `tls` | A server with its own certificate. The traffic is only decrypted there | `host:port` |

```bash
flare start 8443 --protocol https
flare start 5432 --protocol tcp --ttl 30m
```

### Logging in

`microsoft` and `tailscale` need an account. The first time, `flare start` prints a link to open instead of the URL:

```
$ flare start 8080 --provider tailscale
Login required. Open this link in a browser:

  https://login.tailscale.com/a/1a2b3c4d5e6f

Once the user has done that, run this again. It prints the public URL, or the link for the next step:

  flare start 8080 --provider tailscale
```

Meanwhile the tunnel waits in the background, for up to 15 minutes. There can be a second step: Tailscale also asks to enable Funnel if your account doesn't have it yet. After that, no more links are needed until the login expires.

With `--wait`, the command stays there and shows one link after the other until it has the URL.

### Without a command

This runs a tunnel until Ctrl+C:

```bash
# Basic usage with Cloudflare (default) - expose port 8080 with verbose output
flare --port 8080 -v

# Use another provider
flare --port 8080 --tunnel serveo

# TCP forwarding with Serveo, which needs an account there
flare --port 5432 --tcp
```

```
-p, --port     Local port to expose (required)
-t, --timeout  Tunnel start timeout in seconds (default: 30)
-v, --verbose  Show detailed progress output
--tunnel       Tunnel provider to use, see flare providers (default: cloudflare)
--tcp          Use Serveo with TCP forwarding (overrides --tunnel)
```

### Scripts

The result goes to stdout, everything else to stderr, so this works:

```bash
url=$(flare start 8080 --ttl 1h)
```

With `--json` every command prints a single JSON object. For `flare start` it looks like this:

```json
{"name": "cloudflare-8080", "status": "running", "url": "https://example.trycloudflare.com", "port": 8080, "protocol": "http", "provider": "cloudflare", "started_at": "2026-12-27T02:06:25Z", "expires_at": null, "warnings": [], "action": null, "error": null, "reused": false}
```

If something goes wrong, there is an `error` with a `code`, a `message` and maybe a `hint` in it.

| Exit code | Meaning |
|-----------|---------|
| 0 | Done |
| 1 | Failed |
| 2 | Wrong usage |
| 3 | There is no such tunnel |
| 4 | Someone has to open a link first, e.g. to [log in](#logging-in). After that, the same command prints the URL, or the next link |

## 🤖 AI Agents

[`skills/flaredantic`](skills/flaredantic/SKILL.md) is an [Agent Skill](https://agentskills.io). It teaches an AI agent when and how to open a tunnel, what to do about problems, and to close it again. This installs it for Claude Code:

```bash
pip install -U flaredantic
mkdir -p ~/.claude/skills/flaredantic
curl -fsSL https://raw.githubusercontent.com/linuztx/flaredantic/main/skills/flaredantic/SKILL.md -o ~/.claude/skills/flaredantic/SKILL.md
```

Then ask for what you need, for example "Let me open this app on my phone". Other agents that support skills can use the same file, only the directory is another one.

The CLI is made for this as well:
- It returns as soon as the URL works, and never waits for input or for you to open a link
- Starting the same tunnel twice returns the one that is running, so there are no leftovers
- If you have to log in, the agent gets the link to show you (exit code 4). When it asks again, it gets the link for the next step, or the URL
- Errors say what to try next

## 🐍 Python API

```python
from flaredantic import FlareTunnel, FlareConfig

# Create a tunnel for your local server running on port 8080
config = FlareConfig(port=8080)
with FlareTunnel(config) as tunnel:
    print(f"Your service is available at: {tunnel.tunnel_url}")
    # Your application code here
    input("Press Enter to stop the tunnel...")
```

All providers work the same way:

| Provider | Classes | Examples |
|----------|---------|----------|
| Cloudflare | `FlareTunnel`, `FlareConfig` | [Cloudflare](docs/examples/Cloudflare.md) |
| Pinggy | `PinggyTunnel`, `PinggyConfig` | [Pinggy](docs/examples/Pinggy.md) |
| bore | `BoreTunnel`, `BoreConfig` | [bore](docs/examples/Bore.md) |
| localhost.run | `LocalhostRunTunnel`, `LocalhostRunConfig` | [localhost.run](docs/examples/LocalhostRun.md) |
| Serveo | `ServeoTunnel`, `ServeoConfig` | [Serveo](docs/examples/Serveo.md) |
| Microsoft Dev Tunnels | `MicrosoftTunnel`, `MicrosoftConfig` | [Microsoft](docs/examples/Microsoft.md) |
| Tailscale Funnel | `TailscaleTunnel`, `TailscaleConfig` | [Tailscale](docs/examples/Tailscale.md) |

### TCP Forwarding

```python
from flaredantic import PinggyTunnel, PinggyConfig

with PinggyTunnel(PinggyConfig(port=5432, protocol="tcp")) as tunnel:
    host, port = tunnel.tunnel_url.split(":")
    print(f"Connect to port {port} of {host}")
    input("Press Enter to stop the tunnel...")
```

### Flask Application

```python
from flask import Flask
from flaredantic import FlareTunnel, FlareConfig

app = Flask(__name__)

@app.route('/')
def hello():
    return 'Hello, World!'

if __name__ == '__main__':
    with FlareTunnel(FlareConfig(port=5000)) as tunnel:
        print(f"Flask app available at: {tunnel.tunnel_url}")
        app.run(port=5000)
```

### Async

```python
import asyncio
from flaredantic import FlareTunnel, FlareConfig

async def main():
    async with FlareTunnel(FlareConfig(port=8080)) as tunnel:
        print(tunnel.tunnel_url)
        await asyncio.sleep(60)

asyncio.run(main())
```

### Tunnels in the Background

These are the ones of `flare start`. They stay open when your program ends:

```python
from flaredantic import background

tunnel = background.start(8080, ttl=3600)
print(tunnel.url)

for tunnel in background.list_tunnels():
    print(tunnel.name, tunnel.status, tunnel.url)

background.stop(tunnel)
```

If someone has to open a link first, there is an `ActionRequiredError`, once for each link:

```python
from flaredantic import ActionRequiredError, background

while True:
    try:
        tunnel = background.start(8080, "tailscale")
        break
    except ActionRequiredError as e:
        input(f"{e.action['title']}, open {e.action['url']} and press Enter...")
print(tunnel.url)
```

### Errors

Everything that can go wrong with a tunnel is a `TunnelError`, a `DownloadError` or a `ConfigError`:

```python
from flaredantic import FlaredanticError, FlareTunnel

try:
    with FlareTunnel({"port": 8080}) as tunnel:
        print(tunnel.tunnel_url)
except FlaredanticError as e:
    print(f"{e} ({e.code})")
    if e.hint:
        print(e.hint)
```

A tunnel can also end later, e.g. because of the provider's time limit. `tunnel.wait()` returns when that happens, and `tunnel.failure` tells why.

### Frontends

To show in a web UI what is going on, there are notifications and a `tunnel_manager`. See [examples/server.py](examples/server.py).

## 🔄 Providers

| Provider | Protocols | Account | Good to know |
|----------|-----------|---------|--------------|
| `cloudflare` | http, https | No | The default for http and https. No time limit, but no event streams (SSE) and [up to 200 requests at once](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) |
| `pinggy` | http, https, tcp, tls | No | The default for tcp and tls. Closes tunnels after 60 minutes and shows a warning page in browsers, unless you have a Pro account |
| `bore` | tcp | No | Unencrypted. For [a server of your own](docs/examples/Bore.md), or the public one at bore.pub |
| `localhost.run` | http | No | The URL changes from time to time |
| `serveo` | http, tcp | For tcp | Without an account it closes tunnels after 10 minutes and shows a warning page in browsers |
| `microsoft` | http, https | GitHub | The URL stays the same. Browsers get a warning page on the first visit |
| `tailscale` | http, https | Tailscale | The URL stays the same. The first time, it can take 10 minutes to work |

These are free services, which can be down or change their limits at any time.

## ⚙️ Configuration Options

In Python these are arguments of the config classes. For `flare start`, use `-o KEY=VALUE` if there is no option of its own.

### All Providers

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| port | int | Required | Local port to expose |
| protocol | str | "http" | What the local port speaks, see [Protocols](#protocols). bore: "tcp" |
| bin_dir | Path | ~/.flaredantic | Directory for the program of the provider |
| timeout | int | 30 | Tunnel start timeout in seconds |
| verbose | bool | False | Show detailed progress and debug output |

### Pinggy, localhost.run and Serveo

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| ssh_dir | Path | ~/.flaredantic/ssh | Directory for SSH configuration |
| known_host_file | Path | known_hosts in ssh_dir | File with the keys of the servers |
| token (only Pinggy) | str | None | Token of a Pro account (falls back to the `PINGGY_TOKEN` environment variable) |
| tcp (only Serveo) | bool | False | The same as protocol="tcp" |

### bore

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| server | str | "bore.pub" | The bore server |
| remote_port | int | 0 | Public port, 0 lets the server pick one |
| secret | str | None | Secret of the server, if it needs one |

### Microsoft Dev Tunnels

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| tunnel_id | str | "flaredantic" | Custom tunnel ID |
| device_login | bool | True | Use device login flow |

### Tailscale Funnel

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| hostname | str | "flaredantic" | Machine name in your tailnet, the URL is `https://<hostname>.<tailnet>.ts.net` |
| auth_key | str | None | Auth key to log in without a browser (falls back to the `TS_AUTHKEY` environment variable) |
| use_system | bool | False | Use the installed Tailscale instead of a private one (always the case on macOS and Windows) |

## 📦 Requirements

- **Python 3.9 or newer**
- **Cloudflare, bore, Microsoft Dev Tunnels**: No additional requirements (binary auto-downloaded)
- **Pinggy, localhost.run, Serveo**: Requires an SSH client (`ssh`), which is part of Windows, macOS and most Linux distributions
- **Tailscale Funnel**: A free Tailscale account
  - **Linux**: No additional requirements (binaries auto-downloaded, no root needed)
  - **macOS / Windows**: Requires the [Tailscale app](https://tailscale.com/download)
  - **Note**: The first run asks you to log in and, if needed, to enable Funnel for your tailnet.
  - **Note**: The first time, the URL can take up to 10 minutes to start working while Tailscale publishes its DNS record. See [Tailscale Examples](docs/examples/Tailscale.md#url-not-reachable-right-away).

Downloads, logins and what is known about background tunnels are kept in `~/.flaredantic`. Set the environment variable `FLAREDANTIC_HOME` to use another directory. Programs are only downloaded once: to update one, delete it there, e.g. `~/.flaredantic/cloudflared`.

## 🧪 Development

```bash
pip install -e . --group test
pytest
```

These tests don't need the internet. `FLAREDANTIC_LIVE=1 pytest -s tests/test_live.py` opens real tunnels with every provider, to see whether they still work the way Flaredantic expects.

---
