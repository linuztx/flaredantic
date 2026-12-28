from typing import Tuple
from ...base.downloader import BaseDownloader
from ...core.exceptions import TailscaleDownloadError


class TailscaleDownloader(BaseDownloader):
    """
    Downloader for the Tailscale static binaries (tailscale and tailscaled)
    """
    label = "Tailscale"
    executables = ("tailscale", "tailscaled")
    error_class = TailscaleDownloadError
    use_installed = False  # Both have to be ours, see TailscaleConfig.use_system for the other way

    BASE_URL = "https://pkgs.tailscale.com/stable/"

    def _get_download_url(self) -> Tuple[str, str]:
        import requests

        system, arch = self._platform_info
        # Static binaries are only published for Linux
        if system != "linux" or arch not in ("amd64", "arm64", "arm", "386", "riscv64"):
            raise self._unsupported_platform()
        response = requests.get(self.BASE_URL, params={"mode": "json"}, timeout=30)
        response.raise_for_status()
        filename = response.json()["Tarballs"][arch]
        return self.BASE_URL + filename, filename
