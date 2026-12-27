import os
import re
import subprocess
from typing import Optional
from ...base.tunnel import BaseTunnel
from .config import BoreConfig
from .downloader import BoreDownloader

ADDRESS = re.compile(r"listening at (\S+:\d+)")


class BoreTunnel(BaseTunnel):
    """
    bore tunnel
    """
    name = "bore"
    label = "bore tunnel"
    program = "bore"
    protocols = ("tcp",)
    notes = "unencrypted, through bore.pub or a bore server of your own"
    config_class = BoreConfig

    config: BoreConfig

    def _prepare(self) -> None:
        if not self.binary_path:
            self.binary_path = BoreDownloader(self.config.bin_dir, self.config.verbose).download()

    def _launch(self) -> subprocess.Popen:
        cmd = [str(self.binary_path), "local", str(self.config.port), "--to", self.config.server]
        if self.config.remote_port:
            cmd += ["--port", str(self.config.remote_port)]
        env = dict(os.environ)
        if self.config.secret:
            env["BORE_SECRET"] = self.config.secret  # Other users can see the command line
        return self._spawn(cmd, env=env)

    def _parse_line(self, line: str) -> Optional[str]:
        match = ADDRESS.search(line)
        return match.group(1) if match else None

    def _explain(self, line: str) -> str:
        return "" if " INFO " in line else line
