import os
import re
import subprocess
from typing import Optional
from ...base.ssh import SSHTunnel
from .config import PinggyConfig

# Tunnels have been seen on several domains: a.pinggy.link, run.pinggy-free.link,
# a.free.pinggy.online, ... Pinggy's own pages, which it links to as well, are on pinggy.io.
ADDRESS = re.compile(r"\b(?:(\w+)://)?((?:[\w-]+\.)+pinggy[\w-]*\.(?!io\b)[a-z]+)(?::(\d+))?")
TIME_LIMIT = re.compile(r"tunnel will expire in (\d+) minutes")


class PinggyTunnel(SSHTunnel):
    """
    Pinggy tunnel
    """
    name = "pinggy"
    label = "Pinggy tunnel"
    protocols = ("http", "https", "tcp", "tls")
    notes = "without an account: for 60 minutes"
    config_class = PinggyConfig

    config: PinggyConfig

    def _launch(self) -> subprocess.Popen:
        token = self.config.token or os.environ.get("PINGGY_TOKEN")
        tunnel_type = "http" if self.protocol == "https" else self.protocol
        return self._forward(
            f"{token}+{tunnel_type}@pro.pinggy.io" if token else f"{tunnel_type}@free.pinggy.io",
            0,
            port=443,
            options=self._own_key(),
            command=["x:localServerTls"] if self.protocol == "https" else [],
            secrets=[token]
        )

    def _parse_line(self, line: str) -> Optional[str]:
        limit = TIME_LIMIT.search(line)
        if limit:
            self.time_limit = int(limit.group(1)) * 60
            self._warn(f"Pinggy will close this tunnel in {limit.group(1)} minutes, those of a Pro account stay open")
        match = ADDRESS.search(line)
        if not match:
            return None
        scheme, host, port = match.groups()
        if self.protocol in ("http", "https"):
            return f"https://{host}" if scheme == "https" else None
        if self.protocol == "tls":
            return f"{host}:{port or 443}"
        return f"{host}:{port}" if port else None
