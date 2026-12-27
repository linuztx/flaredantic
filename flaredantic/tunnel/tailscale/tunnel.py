import json
import os
import platform
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
from urllib.parse import urlparse
from ...base.tunnel import BaseTunnel
from ...core.exceptions import TailscaleTunnelError
from ...core.notify import NotifyEvent
from .config import TailscaleConfig
from .downloader import TailscaleDownloader

# Where the Tailscale apps put their CLI when it is not on PATH
SYSTEM_CLI_PATHS = {
    "darwin": Path("/Applications/Tailscale.app/Contents/MacOS/Tailscale"),
    "windows": Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe",
}

# Socket of the private tailscaled, relative to its directory
SOCKET_NAME = "tailscaled.sock"

# Seconds to wait for Let's Encrypt to issue the HTTPS certificate
CERT_TIMEOUT = 60


class TailscaleTunnel(BaseTunnel):
    """
    Tailscale Funnel implementation
    """
    name = "tailscale"
    label = "Tailscale Funnel"
    program = "tailscale funnel"
    protocols = ("http", "https")
    needs_login = True
    notes = "with a Tailscale account, the URL stays the same"
    config_class = TailscaleConfig
    error_class = TailscaleTunnelError

    config: TailscaleConfig

    def __init__(self, config: Union[TailscaleConfig, Dict[str, Any]]) -> None:
        """
        Initialize Tailscale Tunnel

        Args:
            config: TailscaleConfig object or dict with configuration
        """
        super().__init__(config)
        # On Linux a private tailscaled is run in userspace mode (no root needed),
        # elsewhere the installed Tailscale app is used
        self._managed = not self.config.use_system and platform.system().lower() == "linux"
        self._home = self.config.bin_dir.resolve() / "tailscale"
        # Commands run from there so the socket path can stay relative
        # (Unix socket paths are limited to about 107 bytes)
        self._cwd = str(self._home) if self._managed else None
        self._available = False
        self._funnel_disabled = False
        self.config.bin_dir.mkdir(parents=True, exist_ok=True)

    def _cmd(self, *args: str) -> List[str]:
        """
        Build a tailscale CLI command, pointed at the private daemon if there is one
        """
        socket = [f"--socket={SOCKET_NAME}"] if self._managed else []
        return [str(self.binary_path), *socket, *args]

    def _status(self) -> Optional[Dict[str, Any]]:
        """
        Get the local node status, or None if tailscaled is not reachable
        """
        try:
            result = subprocess.run(
                self._cmd("status", "--json", "--peers=false"),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                cwd=self._cwd
            )
            return json.loads(result.stdout) if result.returncode == 0 else None
        except (subprocess.TimeoutExpired, ValueError):
            return None

    def _backend_state(self) -> Optional[str]:
        """
        Get the backend state (e.g. NeedsLogin, Running), or None if tailscaled is not reachable
        """
        status = self._status()
        return status.get("BackendState") if status else None

    def _find_system_cli(self) -> Path:
        """
        Find the CLI of the installed Tailscale app

        Raises:
            TailscaleTunnelError: If Tailscale is not installed
        """
        cli = shutil.which("tailscale")
        if cli:
            return Path(cli)
        candidate = SYSTEM_CLI_PATHS.get(platform.system().lower())
        if candidate and candidate.exists():
            return candidate
        raise TailscaleTunnelError(
            "Tailscale is not installed. Install it from https://tailscale.com/download and try again.",
            code="not_installed"
        )

    def _prepare(self) -> None:
        if not self.binary_path:
            if self._managed:
                # Private, as it holds the node keys and login URLs
                self._home.mkdir(mode=0o700, parents=True, exist_ok=True)
                self.binary_path = TailscaleDownloader(self._home, self.config.verbose).download()
            else:
                self.binary_path = self._find_system_cli()
        self._ensure_daemon()
        self._ensure_logged_in()

    def _ensure_daemon(self) -> None:
        """
        Ensure tailscaled is reachable, starting the private one if needed
        """
        if self._status() is not None:
            self.logger.debug("Using running tailscaled")
            return
        if not self._managed:
            raise TailscaleTunnelError("Tailscale is not running. Start Tailscale and try again.", code="not_running")

        state_dir = self._home / "state"
        state_dir.mkdir(parents=True, exist_ok=True)
        log_path = self._home / "tailscaled.log"
        cmd = [
            str(self._home / "tailscaled"),
            "--tun=userspace-networking",
            f"--statedir={state_dir}",
            f"--socket={SOCKET_NAME}",
            "--port=0"
        ]
        with open(log_path, "w") as log_file:
            process = self._spawn(
                cmd,
                stdout=log_file,
                cwd=self._cwd,
                # Keep its log buffers out of any system-wide Tailscale directory
                env=dict(os.environ, TS_LOGS_DIR=str(state_dir))
            )

        # Wait until it has loaded its state, so the login step sees the real one
        deadline = time.monotonic() + self.config.timeout
        while self._backend_state() in (None, "NoState"):
            self._check_not_stopped()
            if process.poll() is not None:
                raise TailscaleTunnelError(f"tailscaled exited unexpectedly, see {log_path}")
            if time.monotonic() > deadline:
                raise TailscaleTunnelError(f"Timeout waiting for tailscaled to start, see {log_path}", code="timeout")
            self._stop_event.wait(0.5)

    def _ensure_logged_in(self) -> None:
        """
        Ensure the node is logged in to Tailscale.
        Handles the login flow (browser URL or auth key) if not logged in.
        """
        state = self._backend_state()
        if state == "Running":
            self.logger.debug("Already logged in to Tailscale")
            self.notify(NotifyEvent.INFO, "Already logged in to Tailscale")
            if not self._managed:
                return  # Leave the settings of the user's own install alone

        login_args = ["up"]
        if self._managed:
            # The private daemon is ours, so keep its settings in line with the config
            login_args += ["--reset", f"--hostname={self.config.hostname}"]
        auth_key = self.config.auth_key or os.environ.get("TS_AUTHKEY")
        if auth_key and state == "NeedsLogin":
            # Only for an actual login: passing a key makes "up" re-authenticate the node
            login_args.append(f"--authkey={auth_key}")

        process = self._spawn(self._cmd(*login_args), secrets=[auth_key], cwd=self._cwd)
        # Without a connection to Tailscale it would wait forever
        reason = self._let_finish(process, self._handle_login, timeout=self.config.timeout)
        if self._backend_state() != "Running":
            raise TailscaleTunnelError(
                "Tailscale login failed or not completed" + (f": {reason}" if reason else ""),
                code="login_failed"
            )
        self._user_is_done()
        if state != "Running":
            self.notify(NotifyEvent.INFO, "Logged in to Tailscale")

    def _handle_login(self, line: str) -> bool:
        if not line.startswith("https://"):
            return False
        if line.endswith("/admin"):
            # Comes after the login, if the tailnet only lets in what an admin has approved
            self._ask_user("approve_machine", "Approve this machine in the admin console of Tailscale", line)
        else:
            self._ask_user("login", "Login required", line)
        return True

    def _launch(self) -> subprocess.Popen:
        self._available = False
        self._funnel_disabled = False
        scheme = "https+insecure" if self.protocol == "https" else "http"  # Self-signed is fine
        # Foreground mode: the Funnel config is removed again when the process exits
        return self._spawn(self._cmd("funnel", f"{scheme}://localhost:{self.config.port}"), cwd=self._cwd)

    def _parse_line(self, line: str) -> Optional[str]:
        # The public URL is listed under "Available on the internet:"
        if line.startswith("Available on the internet"):
            self._available = True
            self._user_is_done()
        elif line.startswith("https://") and self._available:
            return line.rstrip("/")
        elif line.startswith("https://"):
            # Any URL before that is where Funnel has to be enabled for the tailnet
            self._funnel_disabled = True
            self._ask_user("enable_funnel", "Enable Tailscale Funnel", line)
        return None

    def _is_waiting_for_user(self) -> bool:
        # Tailscale decides whether the command waits until Funnel is enabled, or exits
        return self._funnel_disabled

    def _finish(self, url: str) -> None:
        if self._fetch_certificate(url):
            # Public DNS for a new Funnel name takes a while to appear, and a lookup
            # made before that is cached as "not found" for up to 5 minutes
            self._warn("The URL can take up to 10 minutes to work the first time, while Tailscale publishes its "
                       "DNS record. Opening it before then can keep it failing a few minutes longer.")

    def _fetch_certificate(self, url: str) -> bool:
        """
        Wait until the HTTPS certificate of the Funnel URL is ready, so the first
        visitor doesn't have to. tailscaled 1.100+ starts issuing it as soon as
        Funnel is on (this call then waits for that), older versions only do it
        when the first visitor connects.

        Returns:
            True if it had to be issued, False if it was already cached
        """
        process = self._spawn(
            self._cmd("cert", "--cert-file=-", "--key-file=-", urlparse(url).hostname or ""),
            # Certificate and key are thrown away, tailscaled keeps its own copy
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            cwd=self._cwd
        )
        issued = False
        try:
            # A cached certificate comes back right away
            _, stderr = process.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            issued = True
            message = "Getting the HTTPS certificate, this takes a moment the first time..."
            self.logger.info(message)
            self.notify(NotifyEvent.INFO, message)
            try:
                _, stderr = process.communicate(timeout=CERT_TIMEOUT)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                stderr = "timed out"
        if process.returncode and not self._stop_event.is_set():
            self._warn(f"Could not get the HTTPS certificate yet, the first request will be slow: {stderr.strip()}")
        return issued
