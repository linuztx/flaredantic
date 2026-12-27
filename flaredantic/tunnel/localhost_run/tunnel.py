import re
import subprocess
from typing import Optional
from ...base.ssh import SSHTunnel
from .config import LocalhostRunConfig

URL = re.compile(r"tunneled with tls termination, (https://[\w.-]+)")


class LocalhostRunTunnel(SSHTunnel):
    """
    localhost.run tunnel
    """
    name = "localhost.run"
    label = "localhost.run tunnel"
    protocols = ("http",)
    notes = "the URL changes from time to time"
    url_changes = True
    config_class = LocalhostRunConfig

    config: LocalhostRunConfig

    def _launch(self) -> subprocess.Popen:
        # The user nokey gets a tunnel without an account or SSH key
        return self._forward("nokey@localhost.run", 80)

    def _parse_line(self, line: str) -> Optional[str]:
        match = URL.search(line)
        return match.group(1) if match else None
