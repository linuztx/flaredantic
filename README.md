<div align="center">

<img src="docs/res/tunnel.svg" width="100%" alt="A terminal sends pulses of light through a tunnel toward a city at dusk.">

# Flaredantic

### Localhost, meet the internet.

Give your AI agent a public URL for anything that runs on your machine.<br>
One command opens the tunnel and returns the link, another one closes it.

<p>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache--2.0-A6E3A1?logo=apache&amp;style=for-the-badge&amp;logoColor=white&amp;labelColor=181825" alt="License: Apache 2.0"></a>
  <a href="https://pypi.org/project/flaredantic/"><img src="https://img.shields.io/pypi/v/flaredantic?label=PyPI&amp;color=89DCEB&amp;logo=pypi&amp;style=for-the-badge&amp;logoColor=white&amp;labelColor=181825" alt="Version on PyPI"></a>
  <a href="#quick-start"><img src="https://img.shields.io/badge/Python-3.9%20%7C%203.10%20%7C%203.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-89B4FA?logo=python&amp;style=for-the-badge&amp;logoColor=white&amp;labelColor=181825" alt="Python 3.9 to 3.14"></a>
  <br>
  <a href="https://pepy.tech/project/flaredantic"><img src="https://img.shields.io/badge/dynamic/xml?url=https%3A%2F%2Fstatic.pepy.tech%2Fbadge%2Fflaredantic&amp;query=%28%2F%2F%2A%5Blocal-name%28%29%3D%27text%27%5D%29%5Blast%28%29%5D&amp;label=Total%20downloads&amp;color=F5A97F&amp;style=for-the-badge&amp;logoColor=white&amp;labelColor=181825" alt="Total downloads"></a>
  <a href="https://pepy.tech/project/flaredantic"><img src="https://img.shields.io/badge/dynamic/xml?url=https%3A%2F%2Fstatic.pepy.tech%2Fbadge%2Fflaredantic%2Fmonth&amp;query=%28%2F%2F%2A%5Blocal-name%28%29%3D%27text%27%5D%29%5Blast%28%29%5D&amp;suffix=%2Fmonth&amp;label=Downloads&amp;color=F38BA8&amp;style=for-the-badge&amp;logoColor=white&amp;labelColor=181825" alt="Downloads per month"></a>
  <a href="#support-the-project"><img src="https://img.shields.io/badge/Support-Donate-CBA6F7?logo=githubsponsors&amp;style=for-the-badge&amp;logoColor=white&amp;labelColor=181825" alt="Support Flaredantic"></a>
</p>

[Quick start](#quick-start) ·
[Put it to work](#put-it-to-work) ·
[Built for agents](#built-for-agents) ·
[Providers](#providers) ·
[Command line](#command-line) ·
[Python API](#python-api) ·
[Configuration](#configuration) ·
[Changelog](CHANGELOG.md) ·
[Support](#support-the-project)

</div>

```text
You      My client wants to try the shop. Give them a link that works until tonight.

Agent    $ flare start 3000 --ttl 8h
         https://example-link-for-your-app.trycloudflare.com
         Running in the background, ends in 8h. To stop it: flare stop cloudflare-3000

         Here is a link for your client: https://example-link-for-your-app.trycloudflare.com
         It works for the next 8 hours, as long as this computer is on.
```

---

## Why Flaredantic

Agents build web apps, APIs and webhook handlers on `localhost`, where nobody else can reach them. Tunnel programs can change that, but they are made for a person at a terminal: they run until Ctrl+C, print the URL somewhere in their log, and wait quietly when they need a login. An agent has to work around all of that.

Flaredantic puts one command in front of seven tunnel services, and it works the way agents do. It returns as soon as the link works, and says what to do next if something is missing. By hand and from Python, it is just as useful: a friendly alternative to ngrok and localtunnel.

| What your agent gets | Why it matters |
| --- | --- |
| **A command that returns** | The tunnel stays open in the background while the agent goes on with its work. No blocked shell, no log to search for a URL. |
| **Logins it can pass on** | If a provider needs an account, the command ends with the link for you to open. When the agent runs it again, it goes on with the next step. |
| **Answers it can act on** | The URL on stdout, messages on stderr, JSON from every command, clear exit codes, and errors that say what else may work. |
| **Tunnels that end** | A `--ttl` closes the tunnel on time, even if the agent is long gone. `flare list` shows what is open, also to the next agent. |
| **Seven services, one interface** | Five of them need no account. If one is down or blocked, the next one is an option away. |
| **A skill that comes with it** | It teaches the agent when to open a tunnel, when to ask you first, how long it should stay open, and to close it again. |

## Quick start

### Install Flaredantic

```bash
pip install -U flaredantic
```

It needs Python 3.9 or newer and runs on Linux, macOS, Windows and Android (Termux). `uv tool install flaredantic` and `pipx install flaredantic` work as well. The programs of the providers are downloaded when they are needed.

### Give your agent the skill

```bash
npx skills add linuztx/flaredantic
```

It asks which agents the skill is for, and adds it to the project you are in, or to all your projects with `-g`. Later, `npx skills update` gets you its latest version. [The installer](https://github.com/vercel-labs/skills) supports Claude Code, Codex, Cursor, GitHub Copilot, OpenCode and dozens of other agents. [Alter Zero](https://github.com/linuztx/alter-zero) has a flaredantic skill built in.

<details>
<summary><strong>Install the skill without Node.js</strong></summary>

The skill is [a single file](skills/flaredantic/SKILL.md) in the open [Agent Skills](https://agentskills.io) format. Many agents look for it in `~/.agents/skills`:

```bash
mkdir -p ~/.agents/skills/flaredantic
curl -fsSL https://raw.githubusercontent.com/linuztx/flaredantic/main/skills/flaredantic/SKILL.md -o ~/.agents/skills/flaredantic/SKILL.md
```

Claude Code uses `~/.claude/skills` instead.

</details>

### Ask for a link

> Give me a public link to this app.

That is all. The agent checks that the app is running, opens a tunnel, and gives you the link.

## Put it to work

| You say | Your agent runs |
| --- | --- |
| "Let me try this app on my phone." | `flare start 3000 --ttl 2h` |
| "Receive the webhooks here. The address must not change." | `flare start 8080 --provider microsoft` |
| "Try my local MCP server with a hosted assistant." | `flare start 8000 --provider pinggy --ttl 1h` |
| "Let a colleague into the test database for half an hour." | `flare start 5432 --protocol tcp --ttl 30m` |
| "What is still public? Close all of it." | `flare list`, then `flare stop --all` |

> **Important:** A tunnel makes a local service public, and anyone who has the URL can use it. The skill tells the agent to ask you first if a service without a login holds private data or can change something. Never expose sensitive or unprotected services. Use Flaredantic at your own risk.

## Built for agents

### One command, one answer

```text
$ flare start 3000 --ttl 2h
https://example-link-for-your-app.trycloudflare.com
Running in the background, ends in 2h. To stop it: flare stop cloudflare-3000
```

The URL goes to stdout and everything else to stderr, so this works in a script:

```bash
url=$(flare start 8080 --ttl 1h)
```

The tunnel stays open after the command has returned, and also after the terminal or the agent is closed, until it is stopped or its `--ttl` is over. If you start the same tunnel again, you get the URL of the one that is running.

### Logins, one step at a time

`microsoft` and `tailscale` need an account. The first time, `flare start` doesn't wait silently until someone has logged in. It ends with the link to open, so that the agent can show it to you:

```
$ flare start 8080 --provider tailscale
Login required. Open this link in a browser:

  https://login.tailscale.com/a/1a2b3c4d5e6f

Once the user has done that, run this again. It prints the public URL, or the link for the next step:

  flare start 8080 --provider tailscale
```

Meanwhile the tunnel waits in the background, for up to 15 minutes. There can be a second step: Tailscale also asks to enable Funnel if your account doesn't have it yet. After that, no more links are needed until the login expires.

At a terminal, you can use `--wait`. The command then stays there and shows one link after the other until it has the URL.

### JSON and exit codes

With `--json`, every command prints a JSON object on one line. This is the one of `flare start`:

```json
{
  "name": "cloudflare-8080",
  "status": "running",
  "url": "https://example.trycloudflare.com",
  "port": 8080,
  "protocol": "http",
  "provider": "cloudflare",
  "started_at": "2026-12-27T02:06:25Z",
  "expires_at": null,
  "warnings": [],
  "action": null,
  "error": null,
  "reused": false
}
```

If something goes wrong, there is an `error` with a `code`, a `message` and maybe a `hint` in it. If someone has to log in, `action` has the link.

| Exit code | Meaning |
| --- | --- |
| 0 | Done |
| 1 | Failed |
| 2 | Wrong usage |
| 3 | There is no such tunnel |
| 4 | Someone has to open a link first, e.g. to [log in](#logins-one-step-at-a-time). After that, the same command prints the URL, or the next link |

### What the skill teaches

- **Consent.** Open a tunnel only if you asked for it or agreed to it, and ask first if something private would become public.
- **Limits.** Set a time that fits the task, and tell you when the link ends.
- **The right provider.** Which one lets event streams through, which one keeps its URL, and which one closes after some minutes.
- **Care.** Check the local server and the link before handing it over, and find out what is wrong if visitors get errors.
- **Cleaning up.** Close the tunnel when it is no longer needed.

A skill can make your agent do anything, so read it before you install it: [`skills/flaredantic/SKILL.md`](skills/flaredantic/SKILL.md)

If you build an agent yourself, it can also open [tunnels from Python](#tunnels-in-the-background).

## Providers

`flare start` picks the best one for the protocol. Choose another one with `--provider`:

| Provider | Protocols | Account | Persistent | Timeout | Good to know |
| --- | --- | --- | --- | --- | --- |
| `cloudflare` | http, https | No | No | None | The default for http and https. No event streams (SSE), and [up to 200 requests at once](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) |
| `pinggy` | http, https, tcp, tls | No | No | 60 minutes | The default for tcp and tls. Shows a warning page in browsers. A Pro account lifts both limits |
| `localhost.run` | http | No | No, the URL even changes while it runs | None | `flare list` has the current URL |
| `serveo` | http, tcp | For tcp | No | 10 minutes, 30 with tcp | Shows a warning page in browsers. A free account lifts the 10 minutes |
| `microsoft` | http, https | GitHub | Yes, unless unused for 30 days | None | Shows browsers a warning page on the first visit |
| `tailscale` | http, https | Tailscale | Yes | None | The first time, the URL can take 10 minutes to work |
| `bore` | tcp | No | With `-o remote_port=PORT` | None | Unencrypted. For [a server of your own](docs/examples/Bore.md), or the public one at bore.pub |

**Persistent** means that the same command gives you the same URL again, also after a restart of the computer. **Timeout** is when the provider closes the tunnel, even if its `--ttl` is longer. These are free services, which can be down or change their limits at any time.

### A URL that stays the same

Webhooks, bots and OAuth callbacks need an address that doesn't change. These two have one, and need an account for it:

- **Microsoft Dev Tunnels**, with a GitHub account: `flare start 8080 --provider microsoft`. Every port has its own URL. A second tunnel at the same time needs its own ID: `flare start 3000 --provider microsoft -o tunnel_id=NAME`
- **Tailscale Funnel**, with a Tailscale account: `flare start 8080 --provider tailscale`. There is one URL for your computer, so only one tunnel can be open at a time.

The tunnel doesn't start by itself after a restart of the computer. Run the same command again.

<details>
<summary><strong>What the providers need</strong></summary>

- **Cloudflare, bore, Microsoft Dev Tunnels**: No additional requirements (binary auto-downloaded)
- **Pinggy, localhost.run, Serveo**: Requires an SSH client (`ssh`), which is part of Windows, macOS and most Linux distributions
- **Tailscale Funnel**: A free Tailscale account
  - **Linux**: No additional requirements (binaries auto-downloaded, no root needed)
  - **macOS / Windows**: Requires the [Tailscale app](https://tailscale.com/download)
  - The first run asks you to log in and, if needed, to enable Funnel for your tailnet.
  - The first time, the URL can take up to 10 minutes to start working while Tailscale publishes its DNS record. See [Tailscale Examples](docs/examples/Tailscale.md#url-not-reachable-right-away).

</details>

## Command line

Everything an agent does, you can do as well:

```bash
# Give a local web server a public URL
flare start 8080

# See what is running
flare list

# Stop it
flare stop 8080
```

| Command | Description |
| --- | --- |
| `flare start PORT` | Start a tunnel and print its URL, or print the URL of the one that is running |
| `flare stop TARGET...` | Stop tunnels, given by name, URL or port (all tunnels to it). `flare stop --all` stops all of them |
| `flare list` | Show the running tunnels |
| `flare status TARGET` | Show how a tunnel is doing, why it has ended, or that the local server is no longer running |
| `flare logs TARGET` | Show the log of a tunnel |
| `flare providers` | Show the providers and what they can do |

### Protocols

| Protocol | Local service | Public address |
| --- | --- | --- |
| `http` | A web server | `https://...` |
| `https` | A web server that uses HTTPS itself. Its certificate can be self-signed | `https://...` |
| `tcp` | Any other TCP service, e.g. SSH, a database or a game server | `host:port` |
| `tls` | A server with its own certificate. The traffic is only decrypted there | `host:port` |

```bash
flare start 8443 --protocol https
flare start 5432 --protocol tcp --ttl 30m
```

<details>
<summary><strong>Options of flare start</strong></summary>

| Option | Description |
| --- | --- |
| `--protocol` | What the local port speaks: `http` (default), `https`, `tcp` or `tls`, see [Protocols](#protocols) |
| `--provider` | One of the [providers](#providers) (default: the best one for the protocol) |
| `--ttl` | Stop the tunnel after this time, e.g. `90s`, `15m`, `2h` or `1d` |
| `--name` | Name for the tunnel, to use with the other commands (default: like `cloudflare-8080` or `pinggy-tcp-5432`) |
| `-o KEY=VALUE` | An [option of the provider](#configuration), e.g. `-o hostname=my-app` |
| `-w`, `--wait` | Wait while you open the links to [log in](#logins-one-step-at-a-time) |
| `-f`, `--foreground` | Run until Ctrl+C instead, e.g. in a container |
| `-t`, `--timeout` | How many seconds starting may take, without downloads (default: 30) |
| `-v`, `--verbose` | Show detailed progress |
| `--json` | Print a JSON object, also for errors |

</details>

<details>
<summary><strong>Without a command: a tunnel until Ctrl+C</strong></summary>

```bash
# Basic usage with Cloudflare (default) - expose port 8080 with verbose output
flare --port 8080 -v

# Use another provider
flare --port 8080 --tunnel serveo

# TCP forwarding with Serveo, which needs an account there
flare --port 5432 --tcp
```

```text
-p, --port     Local port to expose (required)
-t, --timeout  Tunnel start timeout in seconds (default: 30)
-v, --verbose  Show detailed progress output
--tunnel       Tunnel provider to use, see flare providers (default: cloudflare)
--tcp          Use Serveo with TCP forwarding (overrides --tunnel)
```

</details>

## Python API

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
| --- | --- | --- |
| Cloudflare | `FlareTunnel`, `FlareConfig` | [Cloudflare](docs/examples/Cloudflare.md) |
| Pinggy | `PinggyTunnel`, `PinggyConfig` | [Pinggy](docs/examples/Pinggy.md) |
| localhost.run | `LocalhostRunTunnel`, `LocalhostRunConfig` | [localhost.run](docs/examples/LocalhostRun.md) |
| Serveo | `ServeoTunnel`, `ServeoConfig` | [Serveo](docs/examples/Serveo.md) |
| Microsoft Dev Tunnels | `MicrosoftTunnel`, `MicrosoftConfig` | [Microsoft](docs/examples/Microsoft.md) |
| Tailscale Funnel | `TailscaleTunnel`, `TailscaleConfig` | [Tailscale](docs/examples/Tailscale.md) |
| bore | `BoreTunnel`, `BoreConfig` | [bore](docs/examples/Bore.md) |

### Tunnels in the background

These are the ones of `flare start`. They stay open when your program ends:

```python
from flaredantic import background

tunnel = background.start(8080, ttl=3600)
print(tunnel.url)

for tunnel in background.list_tunnels():
    print(tunnel.name, tunnel.status, tunnel.url)

background.stop(tunnel)
```

If someone has to open a link first, there is an `ActionRequiredError`. Start the tunnel again after that, as there can be another link:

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

<details>
<summary><strong>TCP forwarding</strong></summary>

```python
from flaredantic import PinggyTunnel, PinggyConfig

with PinggyTunnel(PinggyConfig(port=5432, protocol="tcp")) as tunnel:
    host, port = tunnel.tunnel_url.split(":")
    print(f"Connect to port {port} of {host}")
    input("Press Enter to stop the tunnel...")
```

</details>

<details>
<summary><strong>Flask application</strong></summary>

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

</details>

<details>
<summary><strong>Async</strong></summary>

```python
import asyncio
from flaredantic import FlareTunnel, FlareConfig

async def main():
    async with FlareTunnel(FlareConfig(port=8080)) as tunnel:
        print(tunnel.tunnel_url)
        await asyncio.sleep(60)

asyncio.run(main())
```

</details>

<details>
<summary><strong>Frontends</strong></summary>

To show in a web UI what is going on, e.g. the progress of a download, there are notifications and a `tunnel_manager`. See [examples/server.py](examples/server.py).

</details>

## Configuration

In Python these are arguments of the config classes. For `flare start`, use `-o KEY=VALUE` if there is no option of its own.

| Option | Type | Default | Description |
| --- | --- | --- | --- |
| port | int | Required | Local port to expose |
| protocol | str | "http" | What the local port speaks, see [Protocols](#protocols). bore: "tcp" |
| bin_dir | Path | ~/.flaredantic | Directory for the program of the provider |
| timeout | int | 30 | Tunnel start timeout in seconds |
| verbose | bool | False | Show detailed progress and debug output |

<details>
<summary><strong>Pinggy, localhost.run and Serveo</strong></summary>

| Option | Type | Default | Description |
| --- | --- | --- | --- |
| ssh_dir | Path | ~/.flaredantic/ssh | Directory for SSH configuration |
| known_host_file | Path | known_hosts in ssh_dir | File with the keys of the servers |
| token (only Pinggy) | str | None | Token of a Pro account (falls back to the `PINGGY_TOKEN` environment variable) |
| tcp (only Serveo) | bool | False | The same as protocol="tcp" |

</details>

<details>
<summary><strong>bore</strong></summary>

| Option | Type | Default | Description |
| --- | --- | --- | --- |
| server | str | "bore.pub" | The bore server |
| remote_port | int | 0 | Public port, 0 lets the server pick one |
| secret | str | None | Secret of the server, if it needs one |

</details>

<details>
<summary><strong>Microsoft Dev Tunnels</strong></summary>

| Option | Type | Default | Description |
| --- | --- | --- | --- |
| tunnel_id | str | "flaredantic" | Custom tunnel ID |
| device_login | bool | True | Use device login flow |

</details>

<details>
<summary><strong>Tailscale Funnel</strong></summary>

| Option | Type | Default | Description |
| --- | --- | --- | --- |
| hostname | str | "flaredantic" | Machine name in your tailnet, the URL is `https://<hostname>.<tailnet>.ts.net`. An installed Tailscale keeps its own name |
| auth_key | str | None | Auth key to log in without a browser (falls back to the `TS_AUTHKEY` environment variable) |
| use_system | bool | False | Use the installed Tailscale instead of a private one (always the case on macOS and Windows) |

</details>

Downloads, the login of Tailscale on Linux, and what is known about background tunnels are kept in `~/.flaredantic`. Set the environment variable `FLAREDANTIC_HOME` to use another directory. Programs are only downloaded once: to update one, delete it there, e.g. `~/.flaredantic/cloudflared`.

## Development

```bash
pip install -e . --group test
pytest
```

This needs pip 25.1 or newer. The tests don't use the internet. `FLAREDANTIC_LIVE=1 pytest -s tests/test_live.py` opens real tunnels with the providers that need no account, to see whether they still work the way Flaredantic expects.

### Releases

A release is described in one place, the [changelog](CHANGELOG.md). What users will notice of a change is added there under **Unreleased**. This turns it into a version, and prints the commands to commit, tag and push it:

```bash
python scripts/release.py prepare 0.2.0
```

The tag does the rest: the tests run once more, the package goes to PyPI, and GitHub gets a release with that section of the changelog as its description. `python scripts/release.py notes` shows that description at any time before.

## Support the project

Flaredantic is free and open source. If it saves you or your agent some work, you can sponsor the developer on [GitHub](https://github.com/sponsors/linuztx) or [Ko-fi](https://ko-fi.com/linuztx).

## License

Flaredantic is released under the [Apache License 2.0](LICENSE). Copyright 2024 [linuztx](https://github.com/linuztx).
