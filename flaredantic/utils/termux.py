import os
import shutil
import subprocess
from pathlib import Path

from ..core.exceptions import CloudflaredDownloadError


def is_termux() -> bool:
    """Check if running in Termux"""
    return "TERMUX_VERSION" in os.environ


def cloudflared_installed() -> Path:
    """
    Install termux official cloudflared package if not already installed
    """
    path = shutil.which("cloudflared")
    if path is None:
        # Its output is progress, stdout is for results
        subprocess.run(["pkg", "install", "-y", "cloudflared"], stdin=subprocess.DEVNULL, stdout=2)
        path = shutil.which("cloudflared")
    if path is None:
        raise CloudflaredDownloadError("Could not install cloudflared. Run: pkg install cloudflared")
    return Path(path)
