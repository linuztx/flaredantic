# Changelog

Everything you may notice after an update of Flaredantic is listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Changes are added under **Unreleased** when they are made. `python scripts/release.py prepare X.Y.Z` turns that section into the one of the new version, and once the version is released, it is the description of the release on GitHub.

## [Unreleased]

## [0.2.0] - 2026-12-28

Flaredantic is now made for AI agents as well as for people: one command opens a tunnel and returns its URL, another one closes it.

### Added

- **Tunnels in the background.** `flare start 8080` prints the public URL as soon as it works and returns, while the tunnel stays open. `flare list`, `flare status`, `flare logs` and `flare stop` take care of it from any terminal, by port, name or URL. If you start the same tunnel again, you get the URL of the one that is running.
- **A time limit for tunnels.** With `--ttl 2h`, a tunnel closes by itself, even if whoever opened it is long gone.
- **Output for agents and scripts.** The URL is the only thing on stdout. Every command has `--json`, the exit code tells what kind of problem there is, and errors say what else may work.
- **Logins that don't get stuck.** If a provider needs a login, `flare start` ends with the link to open, so that an agent can pass it on. Run again, it prints the next link or the URL. At a terminal, `--wait` waits for you instead.
- **A skill for AI agents.** `npx skills add linuztx/flaredantic` teaches your agent when to open a tunnel, when to ask you first, which provider fits, and to close it again.
- **Tailscale Funnel**, with a URL that stays the same: `flare start 8080 --provider tailscale`, or `TailscaleTunnel` in Python. On Linux it needs no root, and leaves an installed Tailscale alone.
- **Pinggy, localhost.run and bore**, three more providers that need no account.
- **More protocols.** `--protocol https` is for a local server that uses HTTPS itself, `tcp` for any other service, and `tls` for a server with its own certificate.
- **Background tunnels in Python.** `flaredantic.background` starts, lists and stops the same tunnels as the `flare` command.
- **Errors that tell more in Python.** Each one is a `FlaredanticError` with a `code`, and a `hint` if something else may work. `tunnel.wait()` returns when a tunnel ends, and `tunnel.failure` says why it did.
- `flare providers` shows what the providers can do, and which of them need a login.
- The environment variable `FLAREDANTIC_HOME` sets another directory than `~/.flaredantic` for downloads and everything else that is kept there.
- Python 3.14 and 3.15 are supported, and the package has type hints.

### Changed

- **Python 3.9 or newer is required.** Version 0.1.5 was still listed for 3.6 and newer, but it already needed 3.9.
- **New Cloudflare URLs work for the first visitors too**, because Flaredantic now waits until they do. That usually takes a few seconds. After half a minute, you get the URL with a warning that it may need some more time.
- `flare --port 8080` works as before. It now also closes the tunnel when it is terminated, and exits with 1 if the tunnel ends by itself.
- `BaseTunnel` and `BaseDownloader` do most of the work now. If you have based a provider of your own on them, it has to be adapted.

### Fixed

- **`flare` works on Windows.** It used to end with an error as soon as the tunnel was open.
- **Tunnels no longer freeze.** They did once the program of the provider had printed a certain amount of text.
- **Tunnels no longer stay open** when a program ends without calling `stop()`.
- **Problems are reported.** A tunnel that ended by itself went unnoticed, and when the program of a provider failed at once, that was called a timeout, without the reason it gave.
- A tunnel can be started again after `stop()`, and `stop()` in another thread interrupts `start()`.
- `MicrosoftTunnelError` is a `TunnelError`, as you would expect.
- **Cloudflare**: tunnels work in networks that block QUIC, and no longer end after 24 hours because cloudflared installs an update. If you have a `~/.cloudflared/config.yml` of your own, the port you asked for is published, not the services in that file.
- **Serveo**: on Windows, visitors now reach servers that only listen on `127.0.0.1`, as most development servers do. The key of Serveo's server is remembered even if the path of your home directory has a space in it. With `ControlMaster` in `~/.ssh/config`, the port no longer stays public after the tunnel was closed.
- **Microsoft Dev Tunnels**: a link to the license is no longer shown as the link to log in. In containers without `~/.local/share`, the login is no longer saved in the current directory. If somebody else already has a tunnel with the ID `flaredantic`, one that belongs to your account is used.

## [0.1.5] - 2026-01-01

### Added

- **Microsoft Dev Tunnels**, with a URL that stays the same: `flare --port 8080 --tunnel microsoft`, or `MicrosoftTunnel` and `MicrosoftConfig` in Python. The first time, you log in with GitHub in a browser. `tunnel_id` sets another ID than `flaredantic`.
- **Notifications.** With `notifier.subscribe()`, your program hears about the progress of a download, the URL of a tunnel, errors, and when a tunnel is stopped.
- **`tunnel_manager`** starts and stops the tunnels of all providers in the same way, one at a time.
- An example of a web page that opens tunnels and shows what happens, with FastAPI and server-sent events. It is in `examples`.

### Changed

- The package is described in `pyproject.toml` now, instead of `setup.py` and `requirements.txt`.

### Fixed

- **Serveo works again.** Its tunnels have moved to `serveousercontent.com`, so their URLs were no longer recognized. To find out whether Serveo is up, its SSH server is asked instead of its website.
- An installed SSH client is found on Windows, too.

## [0.1.4] - 2025-03-21

### Added

- **Serveo**, a second provider next to Cloudflare: `flare --port 8080 --tunnel serveo`, or `ServeoTunnel` and `ServeoConfig` in Python. It only needs an SSH client.
- **TCP forwarding** through Serveo, for example for a database: `flare --port 5432 --tcp`, or `ServeoConfig(port=5432, tcp=True)`.
- The exceptions `ServeoError` and `SSHError`.
- A page with examples for each provider, in `docs/examples`.

### Changed

- `requests` and `tqdm` can have any version, so that they fit those of your project.
- The modules `flaredantic.exceptions` and `flaredantic.logging_config` have moved to `flaredantic.core`. Nothing changes for what you import from `flaredantic` itself.

## [0.1.3] - 2025-02-18

### Added

- **Android support, with Termux.** cloudflared is installed from the packages of Termux there, and connects over HTTP/2 instead of QUIC.

### Changed

- cloudflared always connects over QUIC, except in Termux.
- The log begins with the version of Flaredantic.

## [0.1.2] - 2025-02-07

### Added

- Tunnels work with `async with`.
- `BaseTunnel`, `BaseConfig` and `BaseDownloader` in `flaredantic.base`, as the foundation for more providers.

### Changed

- **`TunnelConfig` is called `FlareConfig` now.** The old name still works.
- **The license is Apache 2.0** instead of MIT.
- The code for Cloudflare has moved to `flaredantic.tunnel.cloudflare`. Nothing changes for what you import from `flaredantic` itself.

## [0.1.1] - 2025-01-16

### Added

- **The `flare` command.** `flare --port 8080` opens a tunnel until you press Ctrl+C. `--timeout` sets how long it may take to start, and `--verbose` shows what happens.
- Log messages with the time and their level.
- `flaredantic.__version__`.

### Changed

- The option `verbose` replaces `quiet`: details are only shown if you ask for them. The progress of a download is always shown.

### Fixed

- When a tunnel couldn't be created, the address `api.trycloudflare.com` from the error message was returned as its URL.

## [0.1.0] - 2025-01-12

The first release.

### Added

- **`FlareTunnel`** gives a local port a public HTTPS URL through Cloudflare, without an account. Use it with `with`, or call `start()` and `stop()`.
- **cloudflared is downloaded automatically** on Linux, macOS and Windows, with a progress bar, and kept in `~/.flaredantic`.
- `TunnelConfig` with the options `port`, `bin_dir`, `timeout` and `quiet`. A dictionary works as well.
- The exceptions `CloudflaredError`, `DownloadError` and `TunnelError`.

[Unreleased]: https://github.com/linuztx/flaredantic/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/linuztx/flaredantic/compare/v0.1.5...v0.2.0
[0.1.5]: https://github.com/linuztx/flaredantic/compare/v0.1.4...v0.1.5
[0.1.4]: https://github.com/linuztx/flaredantic/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/linuztx/flaredantic/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/linuztx/flaredantic/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/linuztx/flaredantic/compare/v0.1...v0.1.1
[0.1.0]: https://github.com/linuztx/flaredantic/releases/tag/v0.1
