import re
import subprocess
from typing import Any, Dict, List, Optional, Union
from ...base.tunnel import BaseTunnel
from ...core.exceptions import MicrosoftTunnelError
from ...core.notify import NotifyEvent
from .config import MicrosoftConfig
from .downloader import MicrosoftDownloader

LINK = re.compile(r"https?://\S+")
CODE = re.compile(r"code:\s*([A-Z0-9-]{4,})")
PORT_PROTOCOL = re.compile(r'"protocol"\s*:\s*"(\w+)"')


class MicrosoftTunnel(BaseTunnel):
    """
    Microsoft Dev Tunnel implementation
    """
    name = "microsoft"
    label = "Microsoft Dev Tunnels"
    program = "devtunnel"
    protocols = ("http", "https")
    needs_login = True
    notes = "with a GitHub account, the URL stays the same"
    config_class = MicrosoftConfig
    error_class = MicrosoftTunnelError

    config: MicrosoftConfig

    def __init__(self, config: Union[MicrosoftConfig, Dict[str, Any]]) -> None:
        """
        Initialize Microsoft Tunnel

        Args:
            config: MicrosoftConfig object or dict with configuration
        """
        super().__init__(config)
        self.config.bin_dir.mkdir(parents=True, exist_ok=True)
        self._hosting_port: Optional[int] = None

    def _prepare(self) -> None:
        if not self.binary_path:
            self.binary_path = MicrosoftDownloader(self.config.bin_dir, self.config.verbose).download()
        self._ensure_logged_in()
        self._check_not_stopped()
        self._ensure_tunnel()

    def _run_cmd(self, args: List[str]) -> "subprocess.CompletedProcess[str]":
        cmd = [str(self.binary_path)] + args
        self.logger.debug(f"Running: {' '.join(cmd)}")
        try:
            return subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                encoding="utf-8",
                errors="replace",
                timeout=60
            )
        except subprocess.TimeoutExpired:
            raise MicrosoftTunnelError(f"devtunnel {' '.join(args[:2])} didn't answer in time", code="timeout") from None

    def _is_logged_in(self) -> bool:
        result = self._run_cmd(["user", "show"])
        return result.returncode == 0 and "Logged in as" in result.stdout

    def _ensure_logged_in(self) -> None:
        """
        Ensure user is logged in to Microsoft Dev Tunnel.
        Handles device login flow if not logged in.
        """
        if self._is_logged_in():
            self.logger.debug("User already logged in to Microsoft Dev Tunnels")
            self.notify(NotifyEvent.INFO, "Already logged in to Microsoft Dev Tunnels")
            return

        # Always default to GitHub login. The code to enter is shown as soon as it is printed.
        login_args = ["user", "login", "-g"] + (["-d"] if self.config.device_login else [])
        process = self._spawn([str(self.binary_path)] + login_args)
        # Without a device code it opens a browser, and may not say that it waits for the user
        reason = self._let_finish(
            process, self._handle_login, timeout=self.config.timeout if self.config.device_login else None
        )
        if not self._is_logged_in():
            raise MicrosoftTunnelError(
                "Microsoft Dev Tunnels login failed or not completed" + (f": {reason}" if reason else ""),
                code="login_failed"
            )
        self._user_is_done()

    def _handle_login(self, line: str) -> bool:
        link, code = LINK.search(line), CODE.search(line)
        if not link or self.pending_action:
            return False
        message = f"Login required: {link.group()}"
        if code:
            self._ask_user("login", f"{message} - Code: {code.group(1)}", link.group(), code=code.group(1))
        else:
            self._ask_user("login", message, link.group())
        return True

    def _ensure_tunnel(self) -> None:
        """
        Ensure tunnel and port are created
        """
        tunnel_id, port = self.config.tunnel_id, str(self.config.port)
        # Create tunnel if it doesn't exist
        if self._run_cmd(["show", tunnel_id]).returncode != 0:
            create = self._run_cmd(["create", tunnel_id])
            if create.returncode != 0:
                raise MicrosoftTunnelError(f"Failed to create tunnel: {create.stdout.strip()}")

        # Ensure port exists
        port_args = [tunnel_id, "-p", port]
        if self.protocol == "https":
            port_show = self._run_cmd(["port", "show"] + port_args + ["-j"])
            current = PORT_PROTOCOL.search(port_show.stdout)
            port_exists = port_show.returncode == 0
            if port_exists and not (current and current.group(1).lower() in ("https", "auto")):
                # The protocol of a port can't be changed, it takes a new one
                self._run_cmd(["port", "delete"] + port_args)
                port_exists = False
        else:
            port_exists = self._run_cmd(["port", "show"] + port_args).returncode == 0
        if not port_exists:
            port_create = self._run_cmd(["port", "create"] + port_args + ["--protocol", self.protocol])
            if port_create.returncode != 0:
                raise MicrosoftTunnelError(f"Failed to create port: {port_create.stdout.strip()}")

    def _launch(self) -> subprocess.Popen:
        self._hosting_port = None
        return self._spawn([str(self.binary_path), "host", self.config.tunnel_id, "--allow-anonymous"])

    def _parse_line(self, line: str) -> Optional[str]:
        label, _, value = line.partition(":")
        value = value.strip()
        # Each port of the tunnel is announced, followed by its URLs
        if label == "Hosting port":
            self._hosting_port = int(value) if value.isdigit() else None
            if self._hosting_port not in (None, self.config.port):
                self._warn(
                    f"Port {value} is public as well, it was added to the tunnel {self.config.tunnel_id} earlier. To "
                    f"remove it: {self.binary_path} port delete {self.config.tunnel_id} -p {value}"
                )
        elif label == "Connect via browser" and self._hosting_port == self.config.port:
            return value.split(",")[-1].strip() or None
        return None
