"""
What is known about background tunnels: a file for each in ~/.flaredantic/tunnels, that
the process running the tunnel keeps up to date
"""
import calendar
import json
import os
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, TypeVar

from ..base.config import flaredantic_home
from ..core.process import IS_WINDOWS, ProcessRef, file_lock

# States of a background tunnel
STARTING = "starting"
ACTION_REQUIRED = "action_required"  # Waits for someone to open a link
RUNNING = "running"
FAILED = "failed"
EXPIRED = "expired"  # Its time to live was over

TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

T = TypeVar("T")


@dataclass
class BackgroundTunnel:
    """
    A tunnel in the background, as of when it was looked up

    Attributes:
        name: Like cloudflare-8080 or pinggy-tcp-5432, unless it was given another one
        provider: The provider
        protocol: http, https, tcp or tls
        port: The local port
        options: Other options of the provider, except for secret ones
        status: starting, action_required, running, failed or expired
        url: The public URL (host:port for tcp and tls), while it is running
        message: What it is doing, while it is starting
        action: What someone has to do, for action_required: type, title, message, url
            and maybe a code
        error: Why it isn't running any more, for failed: code, message and maybe a hint
        warnings: What to know about it, while it is running
        ttl: Seconds after which it stops by itself, from when it is running
        started_at: When it was started (UTC)
        expires_at: When it will end, because of its ttl or a time limit of the provider (UTC)
        reused: From start(): whether it had been started before
        worker: The process that runs it, see worker.py
        children: The processes of the tunnel program
    """
    name: str
    provider: str
    protocol: str
    port: int
    options: Dict[str, Any] = field(default_factory=dict)
    status: str = STARTING
    url: Optional[str] = None
    message: str = ""
    action: Optional[Dict[str, Any]] = None
    error: Optional[Dict[str, Any]] = None
    warnings: List[str] = field(default_factory=list)
    ttl: Optional[float] = None
    started_at: str = ""
    expires_at: Optional[str] = None
    reused: bool = False
    worker: Optional[ProcessRef] = None
    children: List[ProcessRef] = field(default_factory=list)

    @property
    def is_active(self) -> bool:
        """Whether it is running, or about to"""
        return self.status in (STARTING, ACTION_REQUIRED, RUNNING)

    def end(self, status: str, error: Optional[Dict[str, Any]] = None) -> None:
        """
        Note that it isn't running any more
        """
        self.status = status
        self.error = error
        self.url = self.action = None
        self.message = ""
        self.warnings = []
        self.children = []


def timestamp(seconds: Optional[float] = None) -> str:
    """
    Format a time (default: now) for BackgroundTunnel
    """
    return time.strftime(TIME_FORMAT, time.gmtime(seconds))


def seconds_until(timestamp: str) -> float:
    """
    Get how far away a time of BackgroundTunnel is
    """
    return calendar.timegm(time.strptime(timestamp, TIME_FORMAT)) - time.time()


def directory() -> Path:
    return flaredantic_home() / "tunnels"


def log_path(name: str) -> Path:
    return directory() / f"{name}.log"


@contextmanager
def lock() -> Iterator[None]:
    """
    Keep others from starting or stopping background tunnels meanwhile
    """
    directory().mkdir(mode=0o700, parents=True, exist_ok=True)
    with file_lock(directory() / ".lock"):
        yield


def load(name: str) -> Optional[BackgroundTunnel]:
    """
    Look up a tunnel, None if there is no such tunnel
    """
    tunnel = _read(name)
    if not tunnel or not _has_died(tunnel):
        return tunnel
    # Before it exits, its process writes down how the tunnel ended. It may just have done that.
    tunnel = _read(name)
    if not tunnel or not _has_died(tunnel):
        return tunnel
    # It was killed. The programs it had started must not keep the port public with nobody in charge.
    for child in tunnel.children:
        child.stop()
    tunnel.end(FAILED, {
        "code": "killed",
        "message": "The process running the tunnel has died",
        "hint": f"Its log may tell why: flare logs {name}"
    })
    return tunnel


def load_all() -> List[BackgroundTunnel]:
    """
    Look up all tunnels, oldest first, including those that have ended by themselves
    """
    tunnels = [load(path.stem) for path in directory().glob("*.json")]
    return sorted((tunnel for tunnel in tunnels if tunnel), key=lambda tunnel: (tunnel.started_at, tunnel.name))


def save(tunnel: BackgroundTunnel) -> None:
    path = _path(tunnel.name)
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_text(json.dumps(asdict(tunnel)), encoding="utf-8")
    _retry(lambda: os.replace(part, path))


def mark_action(tunnel: BackgroundTunnel) -> None:
    """
    Note that someone was told what to do for this tunnel. That has a file of its own, as
    only the process of the tunnel writes to the other one.
    """
    _action_path(tunnel.name).write_text(json.dumps([tunnel.started_at, tunnel.action]), encoding="utf-8")


def is_action_marked(tunnel: BackgroundTunnel) -> bool:
    """
    Whether someone was told already what is to do now
    """
    try:
        marked = json.loads(_action_path(tunnel.name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return marked == [tunnel.started_at, tunnel.action]


def delete(name: str) -> None:
    for path in (_path(name), log_path(name), _action_path(name)):
        try:
            _retry(path.unlink)
        except FileNotFoundError:
            pass


def prune(max_age: float) -> None:
    """
    Forget about tunnels that ended more than max_age seconds ago
    """
    for tunnel in load_all():
        if not tunnel.is_active and time.time() - _path(tunnel.name).stat().st_mtime > max_age:
            delete(tunnel.name)


def _path(name: str) -> Path:
    return directory() / f"{name}.json"


def _action_path(name: str) -> Path:
    return directory() / f"{name}.action"


def _read(name: str) -> Optional[BackgroundTunnel]:
    try:
        data = json.loads(_retry(lambda: _path(name).read_text(encoding="utf-8")))
        known = {field.name for field in fields(BackgroundTunnel)}
        tunnel = BackgroundTunnel(**{key: value for key, value in data.items() if key in known})
        tunnel.worker = ProcessRef(*tunnel.worker) if tunnel.worker else None
        tunnel.children = [ProcessRef(*child) for child in tunnel.children]
        return tunnel
    except (FileNotFoundError, ValueError, TypeError, AttributeError):
        return None  # Not there, or not something that this version has written


def _has_died(tunnel: BackgroundTunnel) -> bool:
    return tunnel.is_active and not (tunnel.worker and tunnel.worker.is_running())


def _retry(action: Callable[[], T]) -> T:
    """
    Do something with a file that another process may have open, which Windows refuses
    """
    for _ in range(50):
        try:
            return action()
        except PermissionError:
            if not IS_WINDOWS:
                raise
            time.sleep(0.02)
    return action()
