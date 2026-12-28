"""
Tunnels in the background: they go on when the program that started them has ended, and
any other program can find and stop them. This is what flare start, stop, list, status and
logs use.

    from flaredantic import background

    tunnel = background.start(8080)
    print(tunnel.url)
    ...
    background.stop(tunnel)
"""
import json
import os
import re
import sys
import threading
import time
from dataclasses import asdict, fields
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Type, Union

from ..base.config import BaseConfig
from ..base.tunnel import BaseTunnel
from ..core.exceptions import ActionRequiredError, ConfigError, TunnelError
from ..core.process import ProcessRef, spawn_detached
from ..providers import TunnelProvider, get_provider
from . import store
from .store import BackgroundTunnel

__all__ = [
    "BackgroundTunnel",
    "find",
    "list_tunnels",
    "read_log",
    "start",
    "stop",
]

# Seconds a worker gets to stop its tunnel before it is killed. That can consist of several
# programs, each of which gets TERMINATE_TIMEOUT to exit.
STOP_TIMEOUT = 20

# Seconds it can take until the tunnel program notices that someone has opened a link
NOTICE_TIMEOUT = 15

# Seconds for which tunnels that ended by themselves can still be looked up
REMEMBER = 7 * 24 * 3600

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def start(
    port: int,
    provider: Union[TunnelProvider, str, None] = None,
    protocol: Optional[str] = None,
    *,
    name: Optional[str] = None,
    ttl: Optional[float] = None,
    wait_for_user: bool = False,
    on_progress: Optional[Callable[[BackgroundTunnel], None]] = None,
    **options: Any
) -> BackgroundTunnel:
    """
    Start a tunnel in the background, and return as soon as it can be used. If there is
    one already that is what was asked for, it is returned right away.

    Args:
        port: Local port to expose
        provider: The provider to use (default: whichever a running tunnel uses, or else
            the first one in PROVIDERS that supports the protocol)
        protocol: http, https, tcp or tls (default: http, or else what the provider supports)
        name: Name for the tunnel (default: like cloudflare-8080 or pinggy-tcp-5432)
        ttl: Seconds after which a new tunnel stops by itself
        wait_for_user: Whether to wait if someone has to open a link first, e.g. to log
            in. Otherwise that raises ActionRequiredError. The links are in what
            on_progress gets.
        on_progress: Called with the current state of the tunnel while waiting
        options: More options of the provider, see its config class

    Returns:
        The running tunnel

    Raises:
        ConfigError: If an option is wrong
        ActionRequiredError: If someone has to open a link first. The tunnel waits for
            that in the background. Call this again after that, there can be another
            link before the tunnel is running.
        TunnelError: If the tunnel can't be started, or another one has that name
    """
    if ttl is not None and ttl <= 0:
        raise ConfigError("The time to live must be positive")
    if name and (not NAME.fullmatch(name) or name.isdigit()):
        raise ConfigError(f"Invalid name: {name} (use letters, digits, '.', '_' and '-', but not only digits)")
    tunnel_class = get_provider(provider, protocol)
    config = tunnel_class.check_config(dict(options, port=port, **({"protocol": protocol} if protocol else {})))
    wanted = _describe(tunnel_class, config, name)
    wanted.ttl = ttl

    def is_wanted(tunnel: BackgroundTunnel) -> bool:
        return (
            (tunnel.port, tunnel.protocol) == (wanted.port, wanted.protocol)
            and (not provider or tunnel.provider == wanted.provider)
            and (not name or tunnel.name == name)
            and all(tunnel.options.get(key) == value for key, value in wanted.options.items() if key in options)
        )

    with store.lock():
        store.prune(REMEMBER)
        running = list_tunnels()
        existing = next(filter(is_wanted, running), None)
        if not existing:
            if any(tunnel.name == wanted.name for tunnel in running):
                raise TunnelError(
                    f"{wanted.name} is running already, with other options",
                    code="name_in_use",
                    hint=f"Stop it first (flare stop {wanted.name}), or start another one with --name"
                )
            _launch(wanted, config)
    try:
        tunnel = _wait_until_running(existing or wanted, config.timeout, wait_for_user, on_progress)
    except KeyboardInterrupt:
        if not existing:
            stop(wanted)
        raise
    tunnel.reused = bool(existing)
    return tunnel


def stop(tunnel: BackgroundTunnel) -> None:
    """
    Stop a background tunnel, and forget about it

    Raises:
        TunnelError: If it is still running afterwards
    """
    with store.lock():
        current = store.load(tunnel.name)
        if not current or current.started_at != tunnel.started_at:
            return  # It has been stopped, maybe there even is a new one with that name
        if current.is_active and current.worker:
            current.worker.stop(STOP_TIMEOUT)
            # If it had to be killed (on Windows it always is), this stops what it left behind
            store.load(tunnel.name)
            running = [process for process in (current.worker, *current.children) if process.is_running()]
            if running:
                pids = ", ".join(str(process.pid) for process in running)
                raise TunnelError(f"Could not stop {tunnel.name}, still running: {pids}", code="stop_failed")
        store.delete(tunnel.name)


def list_tunnels() -> List[BackgroundTunnel]:
    """
    Get the background tunnels that are running or about to, oldest first
    """
    return [tunnel for tunnel in store.load_all() if tunnel.is_active]


def find(target: Union[str, int]) -> List[BackgroundTunnel]:
    """
    Find background tunnels by name, local port or URL

    Returns:
        Those that are running or about to. If there are none, those that have ended by
        themselves in the last days.
    """
    target = str(target)
    tunnels = store.load_all()
    matches = [tunnel for tunnel in tunnels if tunnel.name == target] or [
        tunnel for tunnel in tunnels
        if str(tunnel.port) == target or (tunnel.url and _address(tunnel.url) == _address(target))
    ]
    return [tunnel for tunnel in matches if tunnel.is_active] or matches


def read_log(tunnel: BackgroundTunnel, lines: int = 50) -> List[str]:
    """
    Get the last lines of the log of a background tunnel
    """
    try:
        text = store.log_path(tunnel.name).read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return []
    return text.splitlines()[-lines:]


def _describe(tunnel_class: Type[BaseTunnel], config: BaseConfig, name: Optional[str]) -> BackgroundTunnel:
    """
    Get the tunnel start() is asked for, before it is running
    """
    protocol = tunnel_class.protocol_of(config)
    parts = [tunnel_class.name, str(config.port)]
    if protocol != tunnel_class.protocols[0]:
        parts.insert(1, protocol)
    # What makes a difference to the tunnel, and may be written to a file
    shown = {field.name for field in fields(config) if field.repr}
    shown -= {field.name for field in fields(BaseConfig)} | {"protocol"}
    return BackgroundTunnel(
        name=name or "-".join(parts),
        provider=tunnel_class.name,
        protocol=protocol,
        port=config.port,
        options={key: value for key, value in _to_json(config).items() if key in shown},
        started_at=store.timestamp()
    )


def _to_json(config: BaseConfig) -> Dict[str, Any]:
    return {key: str(value) if isinstance(value, Path) else value for key, value in asdict(config).items()}


def _launch(tunnel: BackgroundTunnel, config: BaseConfig) -> None:
    """
    Start the process that runs the tunnel, see worker.py
    """
    if not sys.executable or getattr(sys, "frozen", False):
        raise TunnelError("Tunnels in the background need a Python interpreter, which this program doesn't have")
    # It has to find the same modules as this program, whatever that did to its path
    python_path = os.pathsep.join(os.path.abspath(path) for path in sys.path)
    with open(store.log_path(tunnel.name), "wb") as log:
        process = spawn_detached(
            [sys.executable, "-m", f"{__name__}.worker", tunnel.name],
            output=log,
            cwd=store.directory(),
            env=dict(os.environ, PYTHONPATH=python_path, PYTHONIOENCODING="utf-8")
        )
    tunnel.worker = ProcessRef.of(process.pid)
    store.save(tunnel)
    # It waits for this before it touches the file. The configuration can contain secrets,
    # which is why it is neither in there nor on the command line.
    assert process.stdin is not None
    try:
        with process.stdin:
            process.stdin.write(json.dumps(_to_json(config)).encode())
    except OSError:
        pass  # It has exited already, which will be noticed
    # In case it ends before this program does, someone has to take note of its exit code
    threading.Thread(target=process.wait, daemon=True).start()


def _wait_until_running(
    tunnel: BackgroundTunnel,
    timeout: float,
    wait_for_user: bool,
    on_progress: Optional[Callable[[BackgroundTunnel], None]]
) -> BackgroundTunnel:
    """
    Wait until the tunnel can be used, see start()
    """
    deadline = time.monotonic() + min(timeout, NOTICE_TIMEOUT)
    while True:
        if on_progress:
            on_progress(tunnel)
        if tunnel.status == store.RUNNING:
            return tunnel
        if tunnel.error:
            raise TunnelError(tunnel.error["message"], code=tunnel.error["code"], hint=tunnel.error.get("hint"))
        if tunnel.action and not wait_for_user:
            # Whoever comes back after being given a link has probably opened it. It takes a
            # moment until that is noticed, so don't give them the same one right away.
            repeated = store.is_action_marked(tunnel)
            if not repeated or time.monotonic() > deadline:
                store.mark_action(tunnel)
                raise ActionRequiredError(tunnel.action, repeated=repeated)
        time.sleep(0.1)
        current = store.load(tunnel.name)
        if current and current.error and current.error["code"] == "killed":
            # That may be stop(), which is about to delete it
            with store.lock():
                current = store.load(tunnel.name)
        if not current:
            raise TunnelError(f"{tunnel.name} was stopped before it was ready", code="stopped")
        tunnel = current


def _address(url: str) -> str:
    """
    Get the host (and port) of a URL, which may have no scheme
    """
    return url.rpartition("://")[2].partition("/")[0].lower()
