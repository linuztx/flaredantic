import re
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional, Union
from ...base.tunnel import BaseTunnel
from ...core.exceptions import CloudflaredTunnelError
from ...utils.termux import is_termux
from .config import FlareConfig
from .downloader import FlareDownloader

URL = re.compile(r"https://(?!api\.)[\w-]+\.trycloudflare\.com")
CONNECTED = re.compile(r"Registered tunnel connection|Connection \S+ registered")
# "2026-01-01T00:00:00Z ERR " at the start of a log line
LOG_PREFIX = re.compile(r"^\S+Z ([A-Z]{3}) ")

# cloudflared's settings. A file of our own, as with the user's (~/.cloudflared/config.yml)
# it would publish the services in there instead of the port it is given here.
CLOUDFLARED_CONFIG = """\
# Written by flaredantic
# To install an update cloudflared exits, which would end the tunnel
no-autoupdate: true
# With QUIC blocked (UDP port 7844), switch to HTTP/2 after 15 seconds instead of a minute
max-edge-addr-retries: 1
"""


class FlareTunnel(BaseTunnel):
    """
    Cloudflare quick tunnel
    """
    name = "cloudflare"
    label = "Cloudflare tunnel"
    program = "cloudflared"
    protocols = ("http", "https")
    reason_lines = 1  # It repeats the error that made it give up
    config_class = FlareConfig
    error_class = CloudflaredTunnelError

    config: FlareConfig

    def __init__(self, config: Union[FlareConfig, Dict[str, Any]]) -> None:
        """
        Initialize FlareTunnel with configuration

        Args:
            config: FlareConfig object or dict with configuration parameters
        """
        super().__init__(config)
        self.config.bin_dir.mkdir(parents=True, exist_ok=True)
        self.logger.debug(f"Using binary directory: {self.config.bin_dir}")
        self._assigned_url: Optional[str] = None
        self._last_error: Optional[str] = None

    def _prepare(self) -> None:
        if not self.binary_path:
            self.binary_path = FlareDownloader(self.config.bin_dir, self.config.verbose).download()

    def _write_config(self) -> Path:
        path = self.config.bin_dir / "cloudflared.yml"
        if not path.exists() or path.read_text(encoding="utf-8") != CLOUDFLARED_CONFIG:
            path.write_text(CLOUDFLARED_CONFIG, encoding="utf-8")
        return path

    def _launch(self) -> subprocess.Popen:
        self._assigned_url = None
        self._last_error = None
        cmd = [
            str(self.binary_path),
            "tunnel",
            "--config", str(self._write_config()),
            # auto is QUIC, and HTTP/2 if that doesn't get through
            "--protocol", "http2" if is_termux() else "auto",
            "--url", f"{self.protocol}://localhost:{self.config.port}"
        ]
        if self.protocol == "https":
            cmd.append("--no-tls-verify")  # Local servers use self-signed certificates
        return self._spawn(cmd)

    def _parse_line(self, line: str) -> Optional[str]:
        match = URL.search(line)
        if match:
            self._assigned_url = match.group()
        # The URL is printed before cloudflared is connected. Until it is (and it may never
        # be, see above) visitors get an error page.
        return self._assigned_url if CONNECTED.search(line) else None

    def _on_timeout(self) -> Optional[str]:
        if not self._assigned_url:
            return None
        if self._last_error:
            raise self.error_class(
                f"cloudflared could not connect to Cloudflare in {self.config.timeout}s: {self._last_error}",
                code="timeout",
                hint="Allow outgoing connections to port 7844 (UDP or TCP), or use a provider that needs another port"
            )
        # Nothing went wrong, so it is connected and only says so in other words
        self._warn("cloudflared didn't confirm that it is connected, the URL may not work")
        return self._assigned_url

    def _explain(self, line: str) -> str:
        if "429 Too Many Requests" in line:
            self._hint = "Cloudflare limits how often tunnels can be created. Wait a few minutes, or use another provider"
        match = LOG_PREFIX.match(line)
        if not match:
            return line
        message = line[match.end():]
        if match.group(1) not in ("ERR", "FTL") or message.startswith((" ", "Please try")):
            return ""  # Not an error, or advice on the previous one
        self._last_error = message
        return message
