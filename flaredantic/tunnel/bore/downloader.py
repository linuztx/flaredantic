from typing import Tuple
from ...base.downloader import BaseDownloader


class BoreDownloader(BaseDownloader):
    """
    Downloader for bore
    """
    label = "bore"
    executables = ("bore",)

    RELEASES_URL = "https://github.com/ekzhang/bore/releases/"
    TARGETS = {
        ("linux", "amd64"): "x86_64-unknown-linux-musl",
        ("linux", "arm64"): "aarch64-unknown-linux-musl",
        ("linux", "arm"): "arm-unknown-linux-musleabi",
        ("linux", "386"): "i686-unknown-linux-musl",
        ("darwin", "amd64"): "x86_64-apple-darwin",
        ("darwin", "arm64"): "aarch64-apple-darwin",
        ("windows", "amd64"): "x86_64-pc-windows-msvc",
        ("windows", "arm64"): "x86_64-pc-windows-msvc",  # ARM runs the x86-64 build
        ("windows", "386"): "i686-pc-windows-msvc",
    }

    def _get_download_url(self) -> Tuple[str, str]:
        import requests

        target = self.TARGETS.get(self._platform_info)
        if not target:
            raise self._unsupported_platform()
        # File names contain the version, which is at the end of the URL this redirects to
        response = requests.head(self.RELEASES_URL + "latest", allow_redirects=True, timeout=30)
        response.raise_for_status()
        version = response.url.rsplit("/", 1)[-1]
        extension = "zip" if "windows" in target else "tar.gz"
        filename = f"bore-{version}-{target}.{extension}"
        return f"{self.RELEASES_URL}download/{version}/{filename}", filename
