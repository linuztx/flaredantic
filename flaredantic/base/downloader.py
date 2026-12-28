import os
import platform
import shutil
import tarfile
import tempfile
import time
import zipfile
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, ClassVar, Optional, Tuple, Type

from ..core.exceptions import DownloadError
from ..core.logging_config import setup_logger
from ..core.notify import NotifyEvent, notifier

# Seconds without any data after which a download is given up
STALL_TIMEOUT = 30


class BaseDownloader(ABC):
    """
    Base class for binary downloaders

    A provider sets the class attributes and implements _get_download_url(). The download
    can be the executable itself or an archive (.tgz, .tar.gz or .zip) with the executables.
    """

    # What is downloaded, in messages
    label: ClassVar[str]
    # Executables to install (without .exe). download() returns the path of the first one.
    executables: ClassVar[Tuple[str, ...]]
    error_class: ClassVar[Type[DownloadError]] = DownloadError
    # If the download fails, whether one that is installed on the system will do
    use_installed: ClassVar[bool] = True
    # Whether to show a progress bar on stderr
    show_progress: ClassVar[bool] = True

    def __init__(self, bin_dir: Path, verbose: bool = False) -> None:
        """
        Args:
            bin_dir: Directory to install binaries
            verbose: Enable verbose logging
        """
        self.bin_dir = Path(bin_dir)
        self.verbose = verbose
        self.logger = setup_logger(verbose)

    @abstractmethod
    def _get_download_url(self) -> Tuple[str, str]:
        """
        Get the download for the current platform

        Returns:
            Tuple of (url, filename)
        """

    @property
    def _platform_info(self) -> Tuple[str, str]:
        """
        Get the current platform: linux, darwin or windows, and one of amd64, 386, arm64,
        arm (32-bit) or riscv64 (or what the system calls it, if it is something else)
        """
        system = platform.system().lower()
        machine = platform.machine().lower()
        if machine in ("x86_64", "amd64", "x64"):
            return system, "amd64"
        if machine in ("aarch64", "arm64"):
            return system, "arm64"
        if machine.startswith("arm"):  # armv6l, armv7l, armv8l (64-bit chip, 32-bit system)
            return system, "arm"
        if machine in ("i386", "i486", "i586", "i686", "x86"):
            return system, "386"
        return system, machine

    def _unsupported_platform(self) -> DownloadError:
        return self.error_class(f"{self.label} is not available for {' '.join(self._platform_info)}")

    def notify(self, event: NotifyEvent, message: str, data: Optional[Any] = None) -> None:
        """Send notification to subscribers"""
        notifier.notify(event, message, data)

    def download(self) -> Path:
        """
        Download and install the binary, unless it is there already

        Returns:
            Path to installed binary

        Raises:
            DownloadError: If that fails
        """
        paths = [self._path_of(name) for name in self.executables]
        if all(path.exists() for path in paths):
            self.logger.debug(f"Using existing {self.label} at: {paths[0]}")
            return paths[0]

        try:
            self.bin_dir.mkdir(parents=True, exist_ok=True)
            url, filename = self._get_download_url()
            self.logger.info(f"Downloading {self.label} from: {url}")
            self.notify(NotifyEvent.DOWNLOADING, f"Downloading {self.label}...")
            # Everything happens in a directory of its own until it is complete, so nobody
            # ever runs half a binary: not after an interruption, nor next to another download
            with tempfile.TemporaryDirectory(dir=str(self.bin_dir), prefix="download-") as directory:
                download = Path(directory) / filename
                self._fetch(url, download)
                self._install(download)
        except Exception as e:
            installed = shutil.which(self.executables[0]) if self.use_installed else None
            if installed:
                self.logger.warning(f"Could not download {self.label} ({e}), using {installed}")
                return Path(installed)
            raise self.error_class(f"Failed to download {self.label}: {e}") from e

        self.logger.info(f"Successfully installed {self.label}")
        self.notify(NotifyEvent.DOWNLOAD_COMPLETE, f"{self.label} installed successfully")
        return paths[0]

    def _path_of(self, executable: str) -> Path:
        return self.bin_dir / self._file_name(executable)

    def _file_name(self, executable: str) -> str:
        return f"{executable}.exe" if self._platform_info[0] == "windows" else executable

    def _fetch(self, url: str, target: Path) -> None:
        # Imported when needed, as most flare commands don't
        import requests
        from tqdm import tqdm

        with requests.get(url, stream=True, timeout=STALL_TIMEOUT) as response:
            response.raise_for_status()
            total = int(response.headers.get("content-length", 0))
            downloaded = 0
            last_reported = 0.0
            with open(target, "wb") as file, tqdm(
                total=total,
                unit="iB",
                unit_scale=True,
                desc=f"Downloading {self.label}",
                disable=not self.show_progress
            ) as progress_bar:
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    downloaded += file.write(chunk)
                    progress_bar.update(len(chunk))
                    # Throttle updates to every 0.1 seconds or when complete
                    if total and (time.monotonic() - last_reported >= 0.1 or downloaded >= total):
                        last_reported = time.monotonic()
                        percent = min(downloaded / total * 100, 100.0)
                        self.notify(NotifyEvent.DOWNLOAD_PROGRESS, f"Downloading: {percent:.1f}%", {
                            "downloaded": downloaded,
                            "total": total,
                            "percent": percent
                        })
        if downloaded < total:
            raise OSError(f"the connection was closed after {downloaded} of {total} bytes")

    def _install(self, download: Path) -> None:
        """
        Move the executables from a complete download to where they belong
        """
        unpacked = download.parent / "unpacked"
        unpacked.mkdir()
        wanted = [self._file_name(name) for name in self.executables]

        if download.name.endswith((".tgz", ".tar.gz")):
            with tarfile.open(download, "r:gz") as tar:
                for member in tar:
                    name = member.name.rsplit("/", 1)[-1]
                    source = tar.extractfile(member) if name in wanted and member.isfile() else None
                    if source:
                        with source, open(unpacked / name, "wb") as target:
                            shutil.copyfileobj(source, target)
        elif download.name.endswith(".zip"):
            with zipfile.ZipFile(download) as archive:
                for entry in archive.namelist():
                    name = entry.rsplit("/", 1)[-1]
                    if name in wanted:
                        with archive.open(entry) as source, open(unpacked / name, "wb") as target:
                            shutil.copyfileobj(source, target)
        else:
            download.rename(unpacked / wanted[0])

        missing = [name for name in wanted if not (unpacked / name).exists()]
        if missing:
            raise OSError(f"{', '.join(missing)} not found in {download.name}")
        for name in wanted:
            (unpacked / name).chmod(0o755)
            try:
                os.replace(unpacked / name, self.bin_dir / name)
            except PermissionError:
                # On Windows: another process was faster, and is running it already
                if not (self.bin_dir / name).exists():
                    raise
