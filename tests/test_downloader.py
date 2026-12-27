import io
import os
import tarfile
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from flaredantic import DownloadError
from flaredantic.base import BaseDownloader
from flaredantic.providers import PROVIDERS  # noqa: F401 (imports the downloaders)
from flaredantic.tunnel.bore.downloader import BoreDownloader
from flaredantic.tunnel.cloudflare.downloader import FlareDownloader
from flaredantic.tunnel.microsoft.downloader import MicrosoftDownloader
from flaredantic.tunnel.tailscale.downloader import TailscaleDownloader


class Server:
    """
    A web server with files, that can break off a download
    """
    def __init__(self):
        self.files = {}
        self.requests = []
        self.missing_bytes = 0
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                name = self.path.lstrip("/")
                server.requests.append(name)
                if name not in server.files:
                    self.send_error(404)
                    return
                content = server.files[name]
                self.send_response(200)
                self.send_header("Content-Length", str(len(content) + server.missing_bytes))
                self.end_headers()
                self.wfile.write(content)

            def log_message(self, *args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}/"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self):
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    server = Server()
    yield server
    server.close()


def downloader(server, tmp_path, filename, *executables):
    class Downloader(BaseDownloader):
        label = "Example"
        _platform_info = ("linux", "amd64")

        def _get_download_url(self):
            return server.url + filename, filename

    Downloader.executables = executables
    return Downloader(tmp_path / "bin")


def tgz(files):
    content = io.BytesIO()
    with tarfile.open(fileobj=content, mode="w:gz") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return content.getvalue()


def zipped(files):
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return content.getvalue()


FILES = {"example-1.0/README": b"read me", "example-1.0/one": b"first", "example-1.0/bin/two": b"second"}


@pytest.mark.parametrize("filename, content", [
    ("example.tgz", tgz(FILES)), ("example.tar.gz", tgz(FILES)), ("example.zip", zipped(FILES))
], ids=["tgz", "tar.gz", "zip"])
def test_archive(server, tmp_path, events, filename, content):
    server.files[filename] = content
    path = downloader(server, tmp_path, filename, "one", "two").download()
    assert path == tmp_path / "bin" / "one"
    assert {file.name: file.read_bytes() for file in path.parent.iterdir()} == {"one": b"first", "two": b"second"}
    assert [event for event, _ in events] == ["downloading", "download_progress", "download_complete"]
    assert ("download_progress", "Downloading: 100.0%") in events


def test_executable(server, tmp_path):
    server.files["example-linux"] = b"#!/bin/sh"
    path = downloader(server, tmp_path, "example-linux", "example").download()
    assert path.read_bytes() == b"#!/bin/sh"
    assert os.access(path, os.X_OK)
    # Now it is there
    assert downloader(server, tmp_path, "example-linux", "example").download() == path
    assert server.requests == ["example-linux"]


@pytest.mark.parametrize("filename, content, missing_bytes, message", [
    ("example", None, 0, "404"),
    ("example", b"half", 4, ""),
    ("example.tgz", tgz({"other": b""}), 0, "example not found in example.tgz"),
    ("example.zip", b"no archive", 0, "not a zip file"),
], ids=["missing", "incomplete", "archive without the program", "not an archive"])
def test_failure(server, tmp_path, filename, content, missing_bytes, message):
    if content is not None:
        server.files[filename] = content
    server.missing_bytes = missing_bytes
    with pytest.raises(DownloadError, match=f"^Failed to download Example: .*{message}") as error:
        downloader(server, tmp_path, filename, "example").download()
    assert error.value.code == "download_failed"
    assert list((tmp_path / "bin").iterdir()) == [], "leaves something behind"


def test_installed_program_is_used_if_the_download_fails(server, tmp_path, programs):
    installed = programs.install("example", "", programs.path)
    example = downloader(server, tmp_path, "example", "example")
    assert str(example.download()).lower() == str(installed).lower()
    example.use_installed = False
    with pytest.raises(DownloadError):
        example.download()


def test_two_downloads_at_once(server, tmp_path):
    server.files["example"] = b"x" * 1_000_000
    paths = []
    threads = [
        threading.Thread(target=lambda: paths.append(downloader(server, tmp_path, "example", "example").download()))
        for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(paths) == 4 and len(set(paths)) == 1
    assert paths[0].read_bytes() == server.files["example"]


@pytest.mark.parametrize("system, machine, expected", [
    ("Linux", "x86_64", ("cloudflared-linux-amd64", "linux-x64-devtunnel", "x86_64-unknown-linux-musl")),
    ("Linux", "aarch64", ("cloudflared-linux-arm64", "linux-arm64-devtunnel", "aarch64-unknown-linux-musl")),
    ("Linux", "armv7l", ("cloudflared-linux-arm", None, "arm-unknown-linux-musleabi")),
    ("Linux", "i686", ("cloudflared-linux-386", None, "i686-unknown-linux-musl")),
    ("Darwin", "arm64", ("cloudflared-darwin-arm64.tgz", "osx-arm64-devtunnel", "aarch64-apple-darwin")),
    ("Darwin", "x86_64", ("cloudflared-darwin-amd64.tgz", "osx-x64-devtunnel", "x86_64-apple-darwin")),
    ("Windows", "AMD64", ("cloudflared-windows-amd64.exe", "devtunnel.exe", "x86_64-pc-windows-msvc")),
    ("Windows", "ARM64", ("cloudflared-windows-amd64.exe", "devtunnel.exe", "x86_64-pc-windows-msvc")),
    ("FreeBSD", "amd64", (None, None, None)),
])
def test_platforms(monkeypatch, tmp_path, system, machine, expected):
    monkeypatch.setattr("platform.system", lambda: system)
    monkeypatch.setattr("platform.machine", lambda: machine)
    cloudflared, devtunnel, bore = expected
    for downloader_class, filename in ((FlareDownloader, cloudflared), (MicrosoftDownloader, devtunnel)):
        if filename:
            url, name = downloader_class(tmp_path)._get_download_url()
            assert name == filename and url == downloader_class.BASE_URL + filename
        else:
            with pytest.raises(DownloadError, match="is not available for"):
                downloader_class(tmp_path)._get_download_url()
    assert BoreDownloader.TARGETS.get(BoreDownloader(tmp_path)._platform_info) == bore


def test_file_names(monkeypatch, tmp_path):
    monkeypatch.setattr("platform.system", lambda: "Windows")
    assert FlareDownloader(tmp_path)._path_of("cloudflared") == tmp_path / "cloudflared.exe"
    monkeypatch.setattr("platform.system", lambda: "Linux")
    assert TailscaleDownloader(tmp_path)._path_of("tailscaled") == tmp_path / "tailscaled"
