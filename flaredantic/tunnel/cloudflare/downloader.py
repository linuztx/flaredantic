from pathlib import Path
from typing import Tuple
from ...base.downloader import BaseDownloader
from ...core.exceptions import CloudflaredDownloadError
from ...utils.termux import is_termux, cloudflared_installed


class FlareDownloader(BaseDownloader):
    """
    Downloader for cloudflared
    """
    label = "cloudflared"
    executables = ("cloudflared",)
    error_class = CloudflaredDownloadError

    BASE_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/"

    def _get_download_url(self) -> Tuple[str, str]:
        system, arch = self._platform_info
        if system == "darwin" and arch in ("amd64", "arm64"):
            filename = f"cloudflared-darwin-{arch}.tgz"
        elif system == "linux" and arch in ("amd64", "arm64", "arm", "386"):
            filename = f"cloudflared-linux-{arch}"
        elif system == "windows":
            # There is no build for ARM, which runs the amd64 one
            filename = f"cloudflared-windows-{'386' if arch == '386' else 'amd64'}.exe"
        else:
            raise self._unsupported_platform()
        return self.BASE_URL + filename, filename

    def download(self) -> Path:
        if is_termux():
            self.logger.debug("Termux environment detected")
            return cloudflared_installed()
        return super().download()
