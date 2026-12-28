import asyncio
import atexit
import os
import re
import subprocess
import threading
import time
import weakref
from abc import ABC, abstractmethod
from collections import deque
from pathlib import Path
from typing import Any, Callable, ClassVar, Deque, Dict, List, Optional, Sequence, Tuple, Type, Union

from ..core.exceptions import ConfigError, FlaredanticError, TunnelError
from ..core.logging_config import highlight, setup_logger
from ..core.notify import NotifyEvent, notifier
from ..core.process import terminate
from .config import BaseConfig

# Color codes some programs print even when their output is not a terminal
ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

# Seconds until a program that doesn't wait for the user is started again
TRY_AGAIN_AFTER = 5


class _Session:
    """
    One run of the tunnel program, from being started until it exits
    """
    def __init__(self, process: subprocess.Popen, reason_lines: int) -> None:
        self.process = process
        self.url: Optional[str] = None
        self.open = False  # start() has handed out the URL
        self.exited = False
        # Something for start() to look at: the URL, the program exiting, or stop()
        self.news = threading.Event()
        self._last_lines: Deque[Tuple[float, str]] = deque(maxlen=reason_lines)

    def add_explanation(self, line: str) -> None:
        self._last_lines.append((time.monotonic(), line))

    @property
    def reason(self) -> str:
        """What the program had to say lately, which explains a failure"""
        recent = time.monotonic() - 10  # Older problems were not the reason
        return " ".join(line for when, line in self._last_lines if when > recent)


class BaseTunnel(ABC):
    """
    Base class for all tunnel implementations

    It runs the program of a provider and takes care of everything around that: starting
    and stopping it from any thread, reading its output, noticing when it exits. A
    provider describes itself with the class attributes below, and implements _launch()
    and _parse_line(), plus _prepare() and _finish() if there is more to do.
    """

    # The provider's name, e.g. for flare start --provider
    name: ClassVar[str]
    # What to call the tunnel in messages, and the program that runs it
    label: ClassVar[str] = "tunnel"
    program: ClassVar[str] = "the tunnel program"
    # Protocols it can carry, see PROTOCOLS. The first one is the default.
    protocols: ClassVar[Tuple[str, ...]] = ("http",)
    # What someone choosing a provider should know
    needs_login: ClassVar[bool] = False
    notes: ClassVar[str] = ""
    # Whether the provider may replace the URL of a running tunnel. Without this the first
    # one counts, more of them are other ways to get to the same tunnel.
    url_changes: ClassVar[bool] = False
    # How many of the program's last lines it takes to tell why it has failed
    reason_lines: ClassVar[int] = 3

    config_class: ClassVar[Type[BaseConfig]]
    error_class: ClassVar[Type[TunnelError]] = TunnelError

    config: Any

    def __init__(self, config: Union[BaseConfig, Dict[str, Any]]) -> None:
        """
        Args:
            config: Configuration of the provider, or a dict with its options
        """
        self.config = self.check_config(config)
        self.logger = setup_logger(self.config.verbose)

        self.tunnel_url: Optional[str] = None
        self.tunnel_process: Optional[subprocess.Popen] = None
        self.binary_path: Optional[Path] = None
        # A link someone has to open before the tunnel can start, e.g. to log in
        self.pending_action: Optional[Dict[str, Any]] = None
        # What the user should know about the running tunnel
        self.warnings: List[str] = []
        # Seconds after which the provider will close it, if it has said so
        self.time_limit: Optional[float] = None
        # Why the tunnel stopped, if it did so by itself
        self.failure: Optional[str] = None
        # Called after any of the above, or the running processes, changed
        self.on_change: Optional[Callable[[], None]] = None

        # What to try if starting fails, set by a provider that recognizes the problem
        self._hint: Optional[str] = None
        self._session: Optional[_Session] = None
        self._children: List[subprocess.Popen] = []
        self._start_lock = threading.Lock()
        self._lock = threading.RLock()  # Protects the state above
        self._stop_event = threading.Event()  # stop() was called, start() clears it
        self._ended = threading.Event()  # No tunnel is open
        self._ended.set()

    @classmethod
    def check_config(cls, config: Union[BaseConfig, Dict[str, Any]]) -> BaseConfig:
        """
        Check a configuration, creating it if it is a dict

        Raises:
            ConfigError: If the provider doesn't support something in it
        """
        if isinstance(config, dict):
            config = cls.config_class.from_options(config)
        protocol = cls.protocol_of(config)
        if protocol not in cls.protocols:
            raise ConfigError(
                f"{cls.name} doesn't support {protocol} (it supports {', '.join(cls.protocols)})",
                code="unsupported_protocol"
            )
        return config

    @classmethod
    def protocol_of(cls, config: BaseConfig) -> str:
        """
        Get what a tunnel with this configuration carries, see PROTOCOLS
        """
        return getattr(config, "protocol", None) or cls.protocols[0]

    # -- What a provider implements -------------------------------------------------

    def _prepare(self) -> None:
        """
        Get what the tunnel program needs, e.g. download it or log in
        """

    @abstractmethod
    def _launch(self) -> subprocess.Popen:
        """
        Start the program that keeps the tunnel open, using _spawn()
        """

    @abstractmethod
    def _parse_line(self, line: str) -> Optional[str]:
        """
        Look at a line of the program's output

        Returns:
            The public URL, once the tunnel is ready to use (host:port for tcp and tls)
        """

    def _on_timeout(self) -> Optional[str]:
        """
        Last chance to come up with the URL when the time is up
        """
        return None

    def _is_waiting_for_user(self) -> bool:
        """
        Whether the program has exited without a URL only because the user hasn't done yet
        what it asked for. Then it is started again until that has changed.
        """
        return False

    def _finish(self, url: str) -> None:
        """
        Do what is left to do before the URL is handed out
        """

    def _explain(self, line: str) -> str:
        """
        Get what is worth showing of a line of output when the tunnel fails, "" for nothing
        """
        return line

    # -- Using a tunnel ---------------------------------------------------------------

    @property
    def protocol(self) -> str:
        """What the tunnel carries, see PROTOCOLS"""
        return self.protocol_of(self.config)

    @property
    def processes(self) -> List[subprocess.Popen]:
        """The running processes that belong to this tunnel"""
        with self._lock:
            return [process for process in self._children if process.poll() is None]

    def start(self) -> str:
        """
        Start the tunnel and wait until it can be used. If it is already running, its
        URL is returned right away.

        Returns:
            The public URL (host:port for tcp and tls)

        Raises:
            DownloadError: If the provider's program can't be downloaded
            TunnelError: If the tunnel can't be started
        """
        with self._start_lock:
            if self.tunnel_url:
                return self.tunnel_url
            self._stop_event.clear()
            self.failure = None
            self.warnings = []
            self.time_limit = None
            self._hint = None
            try:
                url = self._open()
            except Exception as e:
                error = e if isinstance(e, FlaredanticError) else self.error_class(f"Failed to start {self.label}: {e}")
                self.logger.error(str(error))
                self.notify(NotifyEvent.ERROR, str(error))
                self.stop()
                if error is e:
                    raise
                raise error from e
            except BaseException:
                self.stop()  # e.g. Ctrl+C, don't leave anything running
                raise
            self._announce(url)
            return url

    def stop(self) -> None:
        """
        Stop the tunnel, and everything else that was started for it
        """
        self._stop_event.set()
        with self._lock:
            # Taken, so that each is stopped once even if two threads get here
            session, self._session = self._session, None
            children, self._children = self._children, []
            self.tunnel_process = None
            self.tunnel_url = None
            self.pending_action = None
        if session:
            session.news.set()
            self.logger.info(f"Stopping {self.label}...")
        terminate(reversed(children))
        if session:
            self.notify(NotifyEvent.TUNNEL_STOPPED, f"{self.label} stopped")
        self._ended.set()
        self._changed()

    def wait(self, timeout: Optional[float] = None) -> bool:
        """
        Wait until the tunnel ends, because of stop() or by itself (see failure)

        Returns:
            False if it is still running after timeout seconds
        """
        return _wait(self._ended, timeout)

    def notify(self, event: NotifyEvent, message: str, data: Optional[Any] = None) -> None:
        """Send notification to subscribers"""
        notifier.notify(event, message, data)

    def __enter__(self):
        """Context manager support: starts the tunnel."""
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Ensure tunnel is stopped when exiting context."""
        self.stop()

    async def __aenter__(self):
        """Asynchronous context manager support: starts the tunnel."""
        try:
            await asyncio.get_running_loop().run_in_executor(None, self.start)
        except asyncio.CancelledError:
            await self.__aexit__(None, None, None)
            raise
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Ensure tunnel is stopped when exiting async context."""
        await asyncio.get_running_loop().run_in_executor(None, self.stop)

    # -- For providers ----------------------------------------------------------------

    def _spawn(self, cmd: Sequence[str], secrets: Sequence[Optional[str]] = (), **options: Any) -> subprocess.Popen:
        """
        Start a program with its output piped line by line. stop() stops it.

        Args:
            cmd: The command
            secrets: Parts of the command to keep out of the log
            options: More options for Popen
        """
        shown = " ".join(cmd)
        for secret in secrets:
            shown = shown.replace(secret, "***") if secret else shown
        self.logger.debug(f"Running: {shown}")
        popen_options: Dict[str, Any] = dict(
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=1,
            encoding="utf-8",
            errors="replace"
        )
        popen_options.update(options)
        # Either this sees that stop() was called, or stop() sees the process
        with self._lock:
            self._check_not_stopped()
            process = subprocess.Popen(cmd, **popen_options)
            self._children.append(process)
        _tunnels.add(self)
        self._changed()
        return process

    def _check_not_stopped(self) -> None:
        if self._stop_event.is_set():
            raise self.error_class("Stopped before the tunnel was ready", code="stopped")

    def _ask_user(self, action: str, title: str, url: str, code: Optional[str] = None) -> None:
        """
        Ask the user to open a link, which start() then waits for

        Args:
            action: What for, e.g. "login"
            title: The same for the user, e.g. "Login required"
            url: The link
            code: What to enter there, if it asks for a code
        """
        details = {"url": url, "code": code} if code else {"url": url}
        message = f"{title}: {url}" + (f" - Code: {code}" if code else "")
        request = dict(type=action, title=title, message=message, **details)
        if request == self.pending_action:
            return  # The program was started again, see _is_waiting_for_user()
        self.pending_action = request
        shown = message
        for value in details.values():
            shown = shown.replace(value, highlight(value))
        self.logger.info(shown)
        self.notify(NotifyEvent.INFO, message, details)
        self._changed()

    def _user_is_done(self) -> None:
        """
        Note that what _ask_user() asked for has been done
        """
        if self.pending_action:
            self.pending_action = None
            self._changed()

    def _let_finish(
        self,
        process: subprocess.Popen,
        handle_line: Callable[[str], bool],
        timeout: Optional[float] = None
    ) -> str:
        """
        Wait for a program that logs the user in, or something like that, to exit

        Args:
            process: The program, started with _spawn()
            handle_line: Called with each line of its output, returns whether it was of
                use. It calls _ask_user() if the line is a request for the user.
            timeout: Seconds after which the program is stopped, unless the user was asked
                for something. That takes as long as it takes.

        Returns:
            Its last words since the last line of use, which explain a failure
        """
        timed_out = threading.Event()
        finished = threading.Event()

        def watch() -> None:
            if not finished.wait(timeout) and not self.pending_action:
                timed_out.set()
                process.terminate()

        if timeout:
            threading.Thread(target=watch, daemon=True).start()
        last_words: Deque[str] = deque(maxlen=3)
        assert process.stdout is not None
        with process.stdout:
            for raw_line in process.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                self.logger.debug(line)
                if handle_line(line):
                    last_words.clear()
                else:
                    last_words.append(line)
        process.wait()
        finished.set()
        self._check_not_stopped()
        reason = " ".join(last_words)
        if timed_out.is_set():
            raise self.error_class(
                f"{self.label} didn't respond in {timeout}s" + (f": {reason}" if reason else ""), code="timeout"
            )
        return reason

    def _warn(self, message: str) -> None:
        """
        Tell the user something about the tunnel that doesn't keep it from working
        """
        self.warnings.append(message)
        self.logger.warning(message)
        self.notify(NotifyEvent.INFO, message)
        self._changed()

    # -- Internals --------------------------------------------------------------------

    def _open(self) -> str:
        self._prepare()
        self._check_not_stopped()

        message = f"Starting {self.label} on port {self.config.port}..."
        self.logger.info(message)
        self.notify(NotifyEvent.CREATING_TUNNEL, message)

        session, url = self._run_program()
        while not url:
            _wait(self._stop_event, TRY_AGAIN_AFTER)
            session, url = self._run_program()
        self._finish(url)
        with self._lock:
            self._check_not_stopped()
            if session.exited:
                raise self.error_class(self._describe_exit(session), hint=self._hint)
            self.tunnel_url = session.url or url  # It may have changed during _finish()
            session.open = True
            self._ended.clear()
            return self.tunnel_url

    def _run_program(self) -> Tuple[_Session, Optional[str]]:
        """
        Start the tunnel program and wait for the URL, None if it takes another try
        """
        session = _Session(self._launch(), self.reason_lines)
        with self._lock:
            self._session = session
            self.tunnel_process = session.process
        threading.Thread(target=self._read_output, args=(session,), daemon=True).start()
        return session, self._wait_for_url(session)

    def _wait_for_url(self, session: _Session) -> Optional[str]:
        timeout = self.config.timeout
        self.logger.debug(f"Waiting for tunnel URL (timeout: {timeout}s)...")
        _wait(session.news, timeout)
        while self.pending_action and not session.news.is_set():
            _wait(session.news, 1)  # What the user has to do takes as long as it takes

        self._check_not_stopped()
        if session.url:
            return session.url
        if session.exited:
            if self._is_waiting_for_user():
                return None
            raise self.error_class(self._describe_exit(session), hint=self._hint)
        url = self._on_timeout()
        if url:
            return url
        reason = session.reason
        raise self.error_class(
            f"Timeout waiting for tunnel URL ({timeout}s)" + (f": {reason}" if reason else ""),
            code="timeout",
            hint=self._hint
        )

    def _read_output(self, session: _Session) -> None:
        """
        Read the output of the tunnel program until it exits, in a thread of its own.
        It has to go on after the URL is found: a program that nobody reads from blocks
        as soon as the pipe is full (64 KiB), and the tunnel hangs with it.
        """
        stdout = session.process.stdout
        if stdout is not None:
            for raw_line in stdout:
                line = ANSI_ESCAPE.sub("", raw_line).strip()
                if line:
                    self._handle_line(session, line)
            stdout.close()
        session.process.wait()
        self._handle_exit(session)

    def _handle_line(self, session: _Session, line: str) -> None:
        self.logger.debug(line)
        try:
            url = self._parse_line(line)
            explanation = None if url else self._explain(line)
            if explanation:
                session.add_explanation(explanation)
        except Exception:
            self.logger.warning(f"Could not understand the output of {self.program}: {line}", exc_info=True)
            return
        if not url or url == session.url or (session.url and not self.url_changes):
            return
        with self._lock:
            session.url = url
            moved = session.open and self._session is session
            if moved:
                self.tunnel_url = url
        session.news.set()
        if moved:
            self._warn("The provider has given the tunnel a new URL, the old one no longer works")
            self._announce(url)

    def _handle_exit(self, session: _Session) -> None:
        with self._lock:
            session.exited = True
        session.news.set()
        # Ctrl+C reaches the tunnel program as well as this one. Leave stop() a moment
        # to show that this is what happened.
        if not session.open or self._stop_event.wait(0.5):
            return
        with self._lock:
            if self._session is not session:
                return
            self._session = None
            self.tunnel_process = None
            self.tunnel_url = None
            self.failure = f"{self.label} stopped unexpectedly: {self._describe_exit(session)}"
        self.logger.error(self.failure)
        self.notify(NotifyEvent.TUNNEL_STOPPED, f"{self.label} stopped")
        self.notify(NotifyEvent.ERROR, self.failure)
        self._ended.set()
        self._changed()

    def _describe_exit(self, session: _Session) -> str:
        message = f"{self.program} exited with code {session.process.returncode}"
        reason = session.reason
        return f"{message}: {reason}" if reason else message

    def _announce(self, url: str) -> None:
        self.logger.info(f"Tunnel URL: {highlight(url)}")
        self.notify(NotifyEvent.TUNNEL_URL, url, {"url": url})
        self._changed()

    def _changed(self) -> None:
        if self.on_change:
            try:
                self.on_change()
            except Exception:
                self.logger.debug("on_change failed", exc_info=True)


def _wait(event: threading.Event, timeout: Optional[float] = None) -> bool:
    """
    event.wait(timeout), in steps because Ctrl+C can't interrupt it on Windows
    """
    deadline = None if timeout is None else time.monotonic() + timeout
    while not event.is_set():
        remaining = 0.5 if deadline is None else min(0.5, deadline - time.monotonic())
        if remaining <= 0:
            return False
        event.wait(remaining)
    return True


# Tunnels that have started something. It ends with this program at the latest, or the
# port would stay public with nothing left that could stop it.
_tunnels: "weakref.WeakSet[BaseTunnel]" = weakref.WeakSet()


@atexit.register
def _stop_tunnels() -> None:
    for tunnel in list(_tunnels):
        if tunnel.processes:
            tunnel.stop()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_tunnels.clear)  # They are the parent's to stop
