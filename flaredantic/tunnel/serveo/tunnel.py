import re
import subprocess
from typing import Optional
from ...base.ssh import SSHTunnel
from ...core.exceptions import ServeoError, ServeoSSHError
from ...utils.serveo import serveo_port
from .config import ServeoConfig

HTTP_URL = re.compile(r"Forwarding HTTP traffic from (https://\S+)|(https://[\w-]+\.serveousercontent\.com)")
TCP_PORT = re.compile(r"Allocated port (\d+)")


class ServeoTunnel(SSHTunnel):
    """
    Serveo tunnel
    """
    name = "serveo"
    label = "Serveo tunnel"
    protocols = ("http", "tcp")
    notes = "without an account: HTTP only, for 10 minutes"
    config_class = ServeoConfig
    error_class = ServeoError
    ssh_error_class = ServeoSSHError

    config: ServeoConfig

    def _prepare(self) -> None:
        super()._prepare()
        port = serveo_port()
        if port is None:
            raise ServeoError("Serveo server is currently down", code="provider_unavailable")
        self._ssh_port = port

    def _launch(self) -> subprocess.Popen:
        return self._forward("serveo.net", 0 if self.config.tcp else 80, port=self._ssh_port)

    def _parse_line(self, line: str) -> Optional[str]:
        if self.config.tcp:
            match = TCP_PORT.search(line)
            if not match and "forwarding failed" in line:
                self._hint = ("Serveo only forwards TCP for registered accounts, recognized by their SSH key. "
                              "bore and pinggy do it without an account")
            return f"serveousercontent.com:{match.group(1)}" if match else None
        match = HTTP_URL.search(line)
        return match.group(1) or match.group(2) if match else None

    def _finish(self, url: str) -> None:
        # Serveo doesn't mention its limits, and neither whether it knows the user's SSH key
        if self.config.tcp:
            self._warn("Serveo closes TCP tunnels after 30 minutes, or after 10 without traffic")
        else:
            self._warn("Without an account, Serveo closes HTTP tunnels after 10 minutes")
