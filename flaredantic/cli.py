"""
The flare command

stdout is for results, stderr for everything else a person may want to know. With --json
the result is a single JSON object, errors included.
"""
import argparse
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
from dataclasses import fields
from typing import IO, Any, Callable, Dict, List, NoReturn, Optional, Type

from . import background
from .__version__ import __version__
from .background import BackgroundTunnel, store
from .base.config import PROTOCOLS
from .base.ssh import SSHConfig
from .base.tunnel import BaseTunnel
from .core.exceptions import ActionRequiredError, ConfigError, FlaredanticError, TunnelError
from .core.process import IS_WINDOWS
from .providers import PROVIDERS, get_provider, providers_for

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_NOT_FOUND = 3
EXIT_ACTION_REQUIRED = 4
EXIT_INTERRUPTED = 130

EPILOG = """\
examples:
  flare start 8080                   a local web server, at an https:// URL
  flare start 5432 --protocol tcp    any other TCP service, at a host:port
  flare start 8080 --ttl 2h --json   for scripts and agents
  flare stop 8080

exit codes:
  0  done
  1  failed
  2  wrong usage
  3  no such tunnel
  4  someone has to open a link first, which is in the output
"""

START_DESCRIPTION = """\
Start a tunnel in the background and print its URL, as soon as it can be used. If what you
ask for is running already, print the URL of that. The tunnel runs until flare stop.
"""

START_EPILOG = """\
Some providers need someone to log in the first time. Then this prints a link to open and
exits with 4. After that, run it again: it prints the URL, or the link for the next step.

options of the providers, for -o:
{options}
"""


# What to do after opening a link, followed by the command
NEXT_STEP = "Once the user has done that, run this again. It prints the public URL, or the link for the next step"


class UsageError(Exception):
    """
    Raised for wrong arguments, instead of exiting like argparse does
    """
    def __init__(self, message: str, parser: Optional[argparse.ArgumentParser] = None) -> None:
        super().__init__(message)
        self.parser = parser


class NotFoundError(FlaredanticError):
    """Raised if there is no such tunnel"""
    code = "not_found"


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise UsageError(message, self)


def main() -> NoReturn:
    """
    Run the flare command, and exit
    """
    sys.exit(run(sys.argv[1:]))


def run(argv: List[str]) -> int:
    """
    Run the flare command

    Args:
        argv: Its arguments

    Returns:
        Its exit code
    """
    as_json = "--json" in argv
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # Logs can contain what a Windows console can't show
    try:
        exit_code = _run_command(argv)
        sys.stdout.flush()
        return exit_code
    except UsageError as e:
        _print_error("usage", str(e), f"See {e.parser.prog if e.parser else 'flare'} --help", as_json)
        return EXIT_USAGE
    except BrokenPipeError:
        # e.g. flare logs 8080 | head. Python would try to write the rest when it exits.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return EXIT_FAILED
    except (FlaredanticError, OSError) as e:
        _print_error(getattr(e, "code", "os_error"), str(e), getattr(e, "hint", None), as_json)
        if isinstance(e, ConfigError):
            return EXIT_USAGE
        return EXIT_NOT_FOUND if isinstance(e, NotFoundError) else EXIT_FAILED
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED


def _run_command(argv: List[str]) -> int:
    if argv and argv[0].isdigit():
        raise UsageError(f"Unknown command: {argv[0]}. Did you mean: flare start {argv[0]}")
    parser = _create_parser()
    args = parser.parse_args(argv)
    if args.command:
        if args.legacy_port or args.tunnel or args.tcp:
            raise UsageError("--port, --tunnel and --tcp are for flare without a command", args.parser)
        return args.run(args)
    if not argv:
        parser.print_help(sys.stderr)
        return EXIT_USAGE
    if not args.legacy_port:
        parser.error("the following arguments are required: COMMAND or -p/--port")
    return _run_without_command(args)


# -- Commands ---------------------------------------------------------------------------

def _start(args: argparse.Namespace) -> int:
    tunnel_class = get_provider(args.provider, args.protocol)
    options = _parse_options(args.option, tunnel_class, args.parser)
    if args.foreground:
        return _start_in_foreground(args, tunnel_class, options)

    progress = Progress(quiet=args.json, verbose=args.verbose, show_actions=args.wait)
    try:
        tunnel = background.start(
            args.port, args.provider, args.protocol, name=args.name, ttl=args.ttl, timeout=args.timeout,
            wait_for_user=args.wait, on_progress=progress, **options
        )
    except ActionRequiredError as e:
        # Never wait for that by default, not even on a terminal: agents use one as well, and
        # only get to tell someone about the link when the command has ended
        progress.clear()
        assert progress.tunnel
        command = _command_to_repeat(args, progress.tunnel)
        if args.json:
            state = "The user has not done that yet. " if e.repeated else ""
            _print_json(dict(_to_dict(progress.tunnel), hint=f"{state}{NEXT_STEP}: {command}"))
        else:
            state = "Still to do: " if e.repeated else ""
            print(f"{state}{_describe_action(e.action)}\n{NEXT_STEP}:\n\n  {command}", file=sys.stderr)
        return EXIT_ACTION_REQUIRED
    except TunnelError as e:
        if progress.tunnel:
            e.hint = " ".join(filter(None, [e.hint, _next_steps(progress.tunnel)]))
        raise
    finally:
        progress.clear()

    if args.ttl and args.ttl != tunnel.ttl:
        tunnel.warnings.append("The tunnel was running already, --ttl only has an effect on a new one")
    _check_local_servers([tunnel])
    if args.json:
        _print_json(dict(_to_dict(tunnel), reused=tunnel.reused))
        return EXIT_OK
    print(tunnel.url, flush=True)
    _print_warnings(tunnel)
    state = "Already running" if tunnel.reused else "Running"
    end = f", ends in {_time_until(tunnel.expires_at)}" if tunnel.expires_at else ""
    print(f"{state} in the background{end}. To stop it: flare stop {tunnel.name}", file=sys.stderr)
    return EXIT_OK


def _start_in_foreground(args: argparse.Namespace, tunnel_class: Type[BaseTunnel], options: Dict[str, Any]) -> int:
    if args.protocol:
        options["protocol"] = args.protocol
    tunnel = tunnel_class(dict(options, port=args.port, timeout=args.timeout, verbose=args.verbose))

    def show() -> None:
        if args.json:
            _print_json({
                "status": store.RUNNING,
                "url": tunnel.tunnel_url,
                "port": args.port,
                "protocol": tunnel.protocol,
                "provider": tunnel.name,
                "warnings": tunnel.warnings
            })
        else:
            print(tunnel.tunnel_url, flush=True)

    return _run_in_foreground(tunnel, show, args.ttl)


def _run_without_command(args: argparse.Namespace) -> int:
    tunnel_class = get_provider("serveo" if args.tcp else args.tunnel or "cloudflare")
    options = {"port": args.legacy_port, "timeout": args.timeout, "verbose": args.verbose}
    if args.tcp:
        options["protocol"] = "tcp"
    return _run_in_foreground(
        tunnel_class(options), lambda: print("\nTunnel is running! Press Ctrl+C to stop.", flush=True)
    )


def _run_in_foreground(tunnel: BaseTunnel, on_ready: Callable[[], None], ttl: Optional[float] = None) -> int:
    def handle_signal(signum: int, frame: Any) -> None:
        sys.exit(EXIT_OK)

    for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK"):
        signum = getattr(signal, name, None)
        if signum and not (name == "SIGHUP" and signal.getsignal(signum) == signal.SIG_IGN):  # nohup
            signal.signal(signum, handle_signal)
    with tunnel:
        on_ready()
        if tunnel.wait(ttl):
            raise TunnelError(tunnel.failure or "The tunnel was closed", code="closed")
    return EXIT_OK


def _stop(args: argparse.Namespace) -> int:
    if args.all == bool(args.targets):
        raise UsageError("Say which tunnels to stop: by name, port or URL, or --all", args.parser)
    tunnels = {tunnel.name: tunnel for tunnel in background.list_tunnels()} if args.all else {}
    missing = []
    for target in args.targets:
        found = background.find(target)
        tunnels.update((tunnel.name, tunnel) for tunnel in found)
        if not found:
            missing.append(target)

    errors = []
    for tunnel in tunnels.values():
        try:
            background.stop(tunnel)
        except TunnelError as e:
            errors.append(e)
            continue
        if not args.json:
            print(f"Stopped {tunnel.name}" if tunnel.is_active else f"{tunnel.name} was not running any more")
    if errors:
        raise errors[0]
    if missing:
        raise _not_found(missing)
    if args.json:
        _print_json({"stopped": list(tunnels)})
    elif not tunnels:
        print("No tunnels are running", file=sys.stderr)
    return EXIT_OK


def _list(args: argparse.Namespace) -> int:
    tunnels = background.list_tunnels()
    _check_local_servers(tunnels)
    if args.json:
        _print_json({"tunnels": [_to_dict(tunnel) for tunnel in tunnels]})
    elif tunnels:
        _print_table(["NAME", "PORT", "STATUS", "URL", "ENDS IN"], [
            [
                tunnel.name, str(tunnel.port), tunnel.status, tunnel.url or "-",
                _time_until(tunnel.expires_at) if tunnel.expires_at else "-"
            ] for tunnel in tunnels
        ])
        for tunnel in tunnels:
            _print_warnings(tunnel)
            if tunnel.action:
                print(f"{tunnel.name} waits for a link to be opened, see flare status {tunnel.name}", file=sys.stderr)
    else:
        print("No tunnels are running", file=sys.stderr)
    return EXIT_OK


def _status(args: argparse.Namespace) -> int:
    tunnels = _find(args.target)
    _check_local_servers(tunnels)
    if args.json:
        _print_json({"tunnels": [_to_dict(tunnel) for tunnel in tunnels]})
    else:
        for tunnel in tunnels:
            ends = tunnel.expires_at and tunnel.is_active and f"in {_time_until(tunnel.expires_at)}"
            details = {
                "name": tunnel.name,
                "status": tunnel.status,
                "url": tunnel.url,
                "local port": f"{tunnel.port} ({tunnel.protocol})",
                "provider": tunnel.provider,
                "started": tunnel.started_at,
                "ends": ends and f"{ends} ({tunnel.expires_at})",
                "progress": not tunnel.action and tunnel.message,
                "to do": tunnel.action and f"{tunnel.action['title']}, open the link in a browser",
                "link": tunnel.action and tunnel.action["url"],
                "code": tunnel.action and tunnel.action.get("code"),
                "error": tunnel.error and tunnel.error["message"],
                "warning": " ".join(tunnel.warnings)
            }
            print("\n".join(f"{name + ':':<12}{value}" for name, value in details.items() if value))
    states = [tunnel.status for tunnel in tunnels]
    if store.RUNNING in states:
        return EXIT_OK
    return EXIT_ACTION_REQUIRED if store.ACTION_REQUIRED in states else EXIT_FAILED


def _logs(args: argparse.Namespace) -> int:
    tunnel = _find(args.target)[-1]
    lines = background.read_log(tunnel, args.lines)
    if args.json:
        _print_json({"name": tunnel.name, "lines": lines})
    else:
        print("\n".join(lines))
    return EXIT_OK


def _providers(args: argparse.Namespace) -> int:
    if args.json:
        _print_json({"providers": [
            {
                "name": tunnel.name,
                "protocols": tunnel.protocols,
                "needs_login": tunnel.needs_login,
                "notes": tunnel.notes,
                "options": _own_options(tunnel)
            } for tunnel in PROVIDERS.values()
        ]})
    else:
        _print_table(["NAME", "PROTOCOLS", "LOGIN", "NOTES"], [
            [tunnel.name, ", ".join(tunnel.protocols), "yes" if tunnel.needs_login else "no", tunnel.notes]
            for tunnel in PROVIDERS.values()
        ])
    return EXIT_OK


# -- Arguments --------------------------------------------------------------------------

def _create_parser() -> argparse.ArgumentParser:
    parser = Parser(
        prog="flare",
        usage="flare COMMAND ...\n       flare --port PORT [--tunnel PROVIDER] [--tcp] [-t SECONDS] [-v]",
        description="Give a port of this computer a public URL.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--version", action="version", version=f"flaredantic {__version__}")
    commands = parser.add_subparsers(prog="flare", title="commands", dest="command", metavar="COMMAND")

    legacy = parser.add_argument_group("without a command", "Run a tunnel until Ctrl+C.")
    legacy.add_argument("-p", "--port", dest="legacy_port", type=_port, metavar="PORT", help="local port to expose")
    legacy.add_argument(
        "--tunnel", choices=list(PROVIDERS), metavar="PROVIDER", help="see flare providers (default: cloudflare)"
    )
    legacy.add_argument("--tcp", action="store_true", help="TCP forwarding with serveo")
    _add_common_options(legacy)

    def add_command(name: str, run: Callable[[argparse.Namespace], int], help: str, **options: Any) -> Parser:
        options.setdefault("description", help[0].upper() + help[1:] + ".")
        command = commands.add_parser(
            name, help=help, allow_abbrev=False, formatter_class=argparse.RawDescriptionHelpFormatter, **options
        )
        command.set_defaults(run=run, parser=command)
        return command

    def add_json(command: Parser) -> None:
        command.add_argument("--json", action="store_true", help="print a JSON object, also for errors")

    start = add_command(
        "start", _start, "start a tunnel in the background and print its URL",
        description=START_DESCRIPTION, epilog=START_EPILOG.format(options=_describe_options())
    )
    start.add_argument("port", type=_port, metavar="PORT", help="local port to expose")
    start.add_argument(
        "--protocol", choices=PROTOCOLS,
        help="what the local port speaks (default: http). Visitors get an https:// URL for http and https, "
             "and a host:port for tcp and tls."
    )
    start.add_argument(
        "--provider", "--tunnel", dest="provider", choices=list(PROVIDERS), metavar="PROVIDER",
        help="see flare providers (default: the first one there that supports the protocol)"
    )
    start.add_argument("--ttl", type=_duration, metavar="TIME", help="stop after this time, e.g. 90s, 15m, 2h or 1d")
    start.add_argument("--name", help="name for the tunnel (default: like cloudflare-8080)")
    start.add_argument("-o", "--option", action="append", default=[], metavar="KEY=VALUE", help="see below")
    start.add_argument(
        "-w", "--wait", action="store_true",
        help="for people at a terminal: wait while you open the links to log in, instead of exiting with 4"
    )
    start.add_argument("-f", "--foreground", action="store_true", help="run until Ctrl+C instead, e.g. in a container")
    _add_common_options(start, default=argparse.SUPPRESS)
    add_json(start)

    stop = add_command("stop", _stop, "stop tunnels")
    stop.add_argument(
        "targets", nargs="*", metavar="TARGET",
        help="name, port or URL of a tunnel. The port stops all tunnels to it."
    )
    stop.add_argument("-a", "--all", action="store_true", help="stop all of them")
    add_json(stop)

    add_json(add_command("list", _list, "show the running tunnels"))

    status = add_command(
        "status", _status, "show how a tunnel is doing",
        description="Show how a tunnel is doing, or why it isn't running any more. Exits with 0 if it is running."
    )
    status.add_argument("target", metavar="TARGET", help="name, port or URL of the tunnel")
    add_json(status)

    logs = add_command("logs", _logs, "show the log of a tunnel")
    logs.add_argument("target", metavar="TARGET", help="name, port or URL of the tunnel")
    logs.add_argument("-n", "--lines", type=int, default=50, help="how many of the last lines (default: 50)")
    add_json(logs)

    add_json(add_command("providers", _providers, "show the tunnel providers, best first"))
    return parser


def _add_common_options(parser: Any, **options: Any) -> None:
    timeout: Dict[str, Any] = dict({"default": 30}, **options)
    parser.add_argument(
        "-t", "--timeout", type=int, metavar="SECONDS",
        help="how long starting may take, without downloads (default: 30)", **timeout
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="show detailed progress", **options)


def _port(text: str) -> int:
    if not text.isdigit() or not 1 <= int(text) <= 65535:
        raise argparse.ArgumentTypeError(f"invalid port: {text!r} (must be 1 to 65535)")
    return int(text)


def _duration(text: str) -> int:
    seconds = 0
    if re.fullmatch(r"\d+|(\d+[smhd])+", text):
        units = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 24 * 3600}
        seconds = sum(int(number) * units[unit] for number, unit in re.findall(r"(\d+)([smhd]?)", text))
    if not seconds:
        raise argparse.ArgumentTypeError(f"invalid time: {text!r} (use e.g. 90s, 15m, 2h or 1d)")
    return seconds


def _parse_options(pairs: List[str], tunnel_class: Type[BaseTunnel], parser: Parser) -> Dict[str, str]:
    """
    Turn the KEY=VALUE arguments of -o into options for the provider
    """
    # The others have arguments of their own
    names = {field.name for field in fields(tunnel_class.config_class)} - {"port", "protocol", "timeout", "verbose"}
    options = {}
    for pair in pairs:
        name, separator, value = pair.partition("=")
        name = name.replace("-", "_")
        if not separator:
            raise UsageError(f"Invalid option: {pair} (must be KEY=VALUE)", parser)
        if name not in names:
            raise UsageError(f"{tunnel_class.name} has no option {name} (it has {', '.join(sorted(names))})", parser)
        options[name] = value
    return options


def _own_options(tunnel_class: Type[BaseTunnel]) -> Dict[str, Any]:
    """
    Get the options that only this provider has, with their defaults
    """
    common = {field.name for field in fields(SSHConfig)} | {"protocol", "tcp"}
    return {field.name: field.default for field in fields(tunnel_class.config_class) if field.name not in common}


def _describe_options() -> str:
    lines = []
    for tunnel_class in PROVIDERS.values():
        options = [
            name if default is None else f"{name}={str(default).lower() if isinstance(default, bool) else default}"
            for name, default in _own_options(tunnel_class).items()
        ]
        if options:
            lines.append(f"  {tunnel_class.name:<12}{', '.join(options)}")
    return "\n".join(lines)


# -- Helpers ----------------------------------------------------------------------------

class Progress:
    """
    Shows what start is waiting for, if there is someone to see it
    """
    def __init__(self, quiet: bool, verbose: bool, show_actions: bool) -> None:
        """
        Args:
            quiet: Show nothing else than the actions
            verbose: Show the log
            show_actions: Show what someone has to do
        """
        self.tunnel: Optional[BackgroundTunnel] = None  # As of the last call
        self._on_terminal = sys.stderr.isatty() and not quiet
        self._verbose = verbose and not quiet
        self._show_actions = show_actions
        self._action: Optional[Dict[str, Any]] = None
        self._log: Optional[IO[str]] = None
        self._line = ""

    def __call__(self, tunnel: BackgroundTunnel) -> None:
        self.tunnel = tunnel
        if self._show_actions and tunnel.action and tunnel.action != self._action:
            self._action = tunnel.action
            self._show("")
            print(_describe_action(tunnel.action), file=sys.stderr, flush=True)
        if self._verbose:
            if not self._log and tunnel.status != store.RUNNING:
                self._log = open(store.log_path(tunnel.name), encoding="utf-8", errors="replace")
            if self._log:
                sys.stderr.write(self._log.read())
        elif self._on_terminal and tunnel.action:
            # Otherwise start() returns the link right away
            is_waiting = self._show_actions or store.is_action_marked(tunnel)
            self._show("Waiting until that is done..." if is_waiting else "")
        elif self._on_terminal:
            self._show(tunnel.message)

    def clear(self) -> None:
        self._show("")
        if self._log:
            self._log.close()
            self._log = None

    def _show(self, line: str) -> None:
        line = line[:(shutil.get_terminal_size().columns or 80) - 1]  # 0 if the terminal doesn't tell
        if line != self._line:
            print(f"\r{' ' * len(self._line)}\r{line}", end="", file=sys.stderr, flush=True)
            self._line = line


def _find(target: str) -> List[BackgroundTunnel]:
    tunnels = background.find(target)
    if not tunnels:
        raise _not_found([target])
    return tunnels


def _not_found(targets: List[str]) -> NotFoundError:
    running = ", ".join(tunnel.name for tunnel in background.list_tunnels())
    return NotFoundError(
        f"No tunnel for {', '.join(targets)}",
        hint=f"Running: {running}" if running else "No tunnels are running"
    )


def _describe_action(action: Dict[str, Any]) -> str:
    """
    Tell what someone has to do. The link gets a line of its own, so that it is not cut off
    or wrapped where the output is shown.
    """
    code = f" and enter the code {action['code']}" if action.get("code") else ""
    return f"{action['title']}. Open this link in a browser{code}:\n\n  {action['url']}\n"


def _command_to_repeat(args: argparse.Namespace, tunnel: BackgroundTunnel) -> str:
    """
    Get the command that start was called with, for someone who has lost track of it. Without
    the secrets, as the tunnel has got them.
    """
    command = ["flare", "start", str(args.port), "--provider", tunnel.provider]
    for name in ("protocol", "ttl", "name"):
        if getattr(args, name):
            command += [f"--{name}", str(getattr(args, name))]
    secrets = {field.name for field in fields(get_provider(tunnel.provider).config_class) if not field.repr}
    for pair in args.option:
        if pair.partition("=")[0].replace("-", "_") not in secrets:
            command += ["-o", pair]
    if args.json:
        command.append("--json")
    return subprocess.list2cmdline(command) if IS_WINDOWS else shlex.join(command)


def _next_steps(tunnel: BackgroundTunnel) -> str:
    """
    Suggest what to do about a tunnel that doesn't start
    """
    others = [
        other.name for other in providers_for(tunnel.protocol)
        if not other.needs_login and other.name != tunnel.provider
    ]
    suggestion = f"Another provider may work: {', '.join(others)}. " if others else ""
    return f"{suggestion}To see the log: flare logs {tunnel.name}"


def _check_local_servers(tunnels: List[BackgroundTunnel]) -> None:
    """
    Add a warning to the running tunnels whose visitors won't get an answer. Only for web
    servers: something else may take the check for the one connection it waits for.
    """
    for tunnel in tunnels:
        if tunnel.status == store.RUNNING and tunnel.protocol in ("http", "https"):
            try:
                socket.create_connection(("localhost", tunnel.port), timeout=0.5).close()
            except OSError:
                tunnel.warnings.append(
                    f"Nothing is listening on port {tunnel.port}, visitors get an error until something is"
                )


def _print_warnings(tunnel: BackgroundTunnel) -> None:
    sys.stdout.flush()
    for warning in tunnel.warnings:
        print(f"Warning: {warning}", file=sys.stderr)


def _time_until(timestamp: str) -> str:
    """
    Get how far away a time is, e.g. 2h5m. Unlike the time itself, that is the same for
    everyone who may read it.
    """
    seconds = max(round(store.seconds_until(timestamp)), 0)
    if seconds <= 90:
        return f"{seconds}s"
    minutes = round(seconds / 60)
    parts = ((minutes // (24 * 60), "d"), (minutes // 60 % 24, "h"), (minutes % 60, "m"))
    return "".join(f"{number}{unit}" for number, unit in parts if number)


def _to_dict(tunnel: BackgroundTunnel) -> Dict[str, Any]:
    return {key: getattr(tunnel, key) for key in (
        "name", "status", "url", "port", "protocol", "provider",
        "started_at", "expires_at", "warnings", "action", "error"
    )}


def _print_json(data: Dict[str, Any]) -> None:
    print(json.dumps(data), flush=True)


def _print_table(header: List[str], rows: List[List[str]]) -> None:
    widths = [max(map(len, column)) for column in zip(header, *rows)]
    for row in [header, *rows]:
        print("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip())


def _print_error(code: str, message: str, hint: Optional[str], as_json: bool) -> None:
    if as_json:
        _print_json({"error": {"code": code, "message": message, "hint": hint}})
    else:
        print(f"Error: {message}" + (f"\n{hint}" if hint else ""), file=sys.stderr)


if __name__ == "__main__":
    main()
