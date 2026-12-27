import json
import re
import subprocess
from typing import Optional
from ...base.ssh import SSHTunnel
from .config import LocalhostRunConfig

TEXT_URL = re.compile(r"tunneled with tls termination, (https://\S+)")


class LocalhostRunTunnel(SSHTunnel):
    """
    localhost.run tunnel
    """
    name = "localhost.run"
    label = "localhost.run tunnel"
    protocols = ("http",)
    notes = "the URL changes from time to time"
    config_class = LocalhostRunConfig

    config: LocalhostRunConfig

    def _launch(self) -> subprocess.Popen:
        # The user nokey gets a tunnel without an account or SSH key
        return self._forward("nokey@localhost.run", 80, command=["--", "--output", "json"])

    def _parse_line(self, line: str) -> Optional[str]:
        # Also sent when the tunnel gets a new domain
        try:
            event = json.loads(line)
        except ValueError:
            match = TEXT_URL.search(line)
            return match.group(1) if match else None
        if isinstance(event, dict) and event.get("event") == "tcpip-forward" and event.get("address"):
            return f"https://{event['address']}"
        return None

    def _explain(self, line: str) -> str:
        try:
            return json.loads(line).get("message") or ""
        except (ValueError, AttributeError):
            return line
