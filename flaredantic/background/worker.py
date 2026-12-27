"""
The process that runs a background tunnel: python -m flaredantic.background.worker NAME

It is started by start() of this package, which writes the configuration of the provider
to its input. From then on it keeps the file of the tunnel (see store.py) up to date.
SIGTERM stops the tunnel.
"""
import json
import logging
import os
import signal
import sys
import threading
import time
from typing import Any, Dict, Optional

from ..base.downloader import BaseDownloader
from ..base.tunnel import BaseTunnel
from ..core.logging_config import DATE_FORMAT, LOG_FORMAT, setup_logger
from ..core.notify import NotifyData, NotifyEvent, notifier
from ..core.process import ProcessRef
from ..providers import get_provider
from . import store

# Seconds to wait for someone to open a link. After that nobody will, or it has expired.
ACTION_TIMEOUT = 15 * 60

# Bytes the log can have, and how many are left when it is cut
MAX_LOG_SIZE = 1024 * 1024
KEPT_LOG_SIZE = 256 * 1024


class Worker:
    """
    Runs a tunnel and writes down how it is doing
    """
    def __init__(self, record: store.BackgroundTunnel) -> None:
        """
        Args:
            record: The tunnel as it is stored
        """
        self.record = record
        self.tunnel: Optional[BaseTunnel] = None
        self._activity = ""
        self._running_since: Optional[float] = None
        self._lock = threading.Lock()  # Protects the record
        self._closing = False
        self._watched_action: Optional[Dict[str, Any]] = None
        self._action_timer: Optional[threading.Timer] = None
        self._gave_up = False

    def run(self, config: Dict[str, Any]) -> None:
        """
        Run the tunnel until it ends, by itself or because of SIGTERM

        Args:
            config: Configuration of the provider
        """
        status = store.FAILED
        error: Optional[Dict[str, Any]] = None
        try:
            self.tunnel = get_provider(self.record.provider)(config)
            self.tunnel.on_change = self._update
            notifier.subscribe(self._on_event)
            self.tunnel.start()
            if self._wait(self.tunnel):
                error = {"code": "closed", "message": self.tunnel.failure or "The tunnel was closed"}
            else:
                status = store.EXPIRED
        except SystemExit:
            self._close()
            store.delete(self.record.name)  # Whoever stopped it knows
            raise
        except Exception as e:
            error = {"code": getattr(e, "code", "error"), "message": str(e), "hint": getattr(e, "hint", None)}
            if self._gave_up:
                error = {"code": "action_timeout", "message": f"Nobody opened the link in {ACTION_TIMEOUT // 60} minutes"}
        self._close()
        self.record.end(status, error)
        store.save(self.record)

    def _wait(self, tunnel: BaseTunnel) -> bool:
        """
        Wait for the tunnel to end, returns False if its time to live is over before that
        """
        while True:
            remaining = 60.0
            if self.record.ttl and self._running_since:
                # By the clock, as timers stand still while a computer sleeps
                remaining = self._running_since + self.record.ttl - time.time()
            if remaining <= 0:
                return False
            if tunnel.wait(min(remaining, 60)):
                return True

    def _close(self) -> None:
        with self._lock:
            self._closing = True
        if self.tunnel:
            self.tunnel.stop()

    def _on_event(self, data: NotifyData) -> None:
        if data.event in (NotifyEvent.DOWNLOADING, NotifyEvent.CREATING_TUNNEL, NotifyEvent.INFO):
            self._activity = data.message
            self._update(data.message)
        elif data.event == NotifyEvent.DOWNLOAD_PROGRESS and data.data:
            self._update(f"{self._activity} {data.data['percent']:.0f}%")

    def _update(self, message: Optional[str] = None) -> None:
        """
        Write down the state of the tunnel, and what it is doing if that is new
        """
        with self._lock:
            record, tunnel = self.record, self.tunnel
            if not tunnel or tunnel.failure or self._closing:
                return  # run() writes down how it ended
            record.url = tunnel.tunnel_url
            record.action = tunnel.pending_action
            record.warnings = list(tunnel.warnings)
            record.children = [ProcessRef.of(process.pid) for process in tunnel.processes]
            if record.url:
                record.status, record.message = store.RUNNING, ""
                self._running_since = self._running_since or time.time()
                limits = [limit for limit in (record.ttl, tunnel.time_limit) if limit]
                if limits:
                    record.expires_at = store.timestamp(self._running_since + min(limits))
            else:
                record.status = store.ACTION_REQUIRED if record.action else store.STARTING
                # The request for the user is not progress, and is over once it is done
                record.message = "" if record.action else message or record.message
            store.save(record)
            self._watch_action()

    def _watch_action(self) -> None:
        """
        Set how long to wait for someone, which starts again with every link
        """
        if self.record.action == self._watched_action:
            return
        self._watched_action = self.record.action
        if self._action_timer:
            self._action_timer.cancel()
        if self.record.action:
            self._action_timer = threading.Timer(ACTION_TIMEOUT, self._give_up)
            self._action_timer.daemon = True
            self._action_timer.start()

    def _give_up(self) -> None:
        self._gave_up = True
        if self.tunnel:
            self.tunnel.stop()


class LogHandler(logging.StreamHandler):
    """
    Writes to stderr, which is the log file of the tunnel. Some tunnel programs log every
    request that fails, so it is cut when it gets too long.
    """
    def __init__(self, path: str) -> None:
        super().__init__(sys.stderr)
        self.path = path
        self.setFormatter(logging.Formatter(fmt=LOG_FORMAT, datefmt=DATE_FORMAT))

    def emit(self, record: logging.LogRecord) -> None:
        super().emit(record)
        output = sys.stderr.fileno()
        if os.fstat(output).st_size <= MAX_LOG_SIZE:
            return
        with open(self.path, "rb") as file:
            file.seek(-KEPT_LOG_SIZE, os.SEEK_END)
            file.readline()  # The rest of a line
            tail = file.read()
        os.ftruncate(output, 0)
        os.lseek(output, 0, os.SEEK_SET)
        os.write(output, tail)


def _exit(signum: int, frame: Any) -> None:
    signal.signal(signum, signal.SIG_IGN)
    sys.exit(0)  # By way of the cleanup in Worker.run()


def main() -> None:
    name = sys.argv[1]
    for signal_name in ("SIGTERM", "SIGINT", "SIGHUP"):
        if hasattr(signal, signal_name):
            signal.signal(getattr(signal, signal_name), _exit)

    config = json.load(sys.stdin)  # Comes after the file of the tunnel has been written
    record = store.load(name)
    if record is None:
        sys.exit(f"There is no tunnel {name}")
    # In a virtual environment on Windows, what was started is only a launcher for this one
    record.worker = ProcessRef.of(os.getpid())

    BaseDownloader.show_progress = False
    setup_logger().handlers[:] = [LogHandler(str(store.log_path(name)))]
    Worker(record).run(dict(config, verbose=True))


if __name__ == "__main__":
    main()
