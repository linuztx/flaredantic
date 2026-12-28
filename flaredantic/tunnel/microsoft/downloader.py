from typing import Tuple
from ...base.downloader import BaseDownloader
from ...core.exceptions import MicrosoftDownloadError


class MicrosoftDownloader(BaseDownloader):
    """
    Downloader for Microsoft Dev Tunnels binary
    """
    label = "Microsoft Dev Tunnels"
    executables = ("devtunnel",)
    error_class = MicrosoftDownloadError

    BASE_URL = "https://tunnelsassetsprod.blob.core.windows.net/cli/"
    FILENAMES = {
        ("darwin", "arm64"): "osx-arm64-devtunnel",
        ("darwin", "amd64"): "osx-x64-devtunnel",
        ("linux", "arm64"): "linux-arm64-devtunnel",
        ("linux", "amd64"): "linux-x64-devtunnel",
        ("windows", "amd64"): "devtunnel.exe",
        ("windows", "arm64"): "devtunnel.exe",  # ARM runs the x64 build
    }

    def _get_download_url(self) -> Tuple[str, str]:
        filename = self.FILENAMES.get(self._platform_info)
        if not filename:
            raise self._unsupported_platform()
        return self.BASE_URL + filename, filename
