"""
Real tunnels, through the services of the providers. They show whether what the tunnel
programs print is still what flaredantic looks for. Run them with: FLAREDANTIC_LIVE=1 pytest -s tests/test_live.py
"""
import http.server
import os
import shutil
import socket
import ssl
import subprocess
import threading
import time
import uuid

import pytest
import requests

from conftest import wait_for
from flaredantic import ActionRequiredError, background
from flaredantic.tunnel.bore.downloader import BoreDownloader

pytestmark = pytest.mark.skipif("FLAREDANTIC_LIVE" not in os.environ, reason="opens real tunnels")

# Some providers show browsers a warning first, which these turn off
HEADERS = {"User-Agent": "flaredantic-test", "X-Pinggy-No-Screen": "1", "serveo-skip-browser-warning": "1"}


class Site:
    """
    A local web server with a secret only it knows
    """
    def __init__(self, certificate=None):
        self.secret = secret = uuid.uuid4().hex

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(secret)))
                self.end_headers()
                self.wfile.write(secret.encode())

            def log_message(self, *args):
                pass

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        if certificate:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(certificate)
            self._server.socket = context.wrap_socket(self._server.socket, server_side=True)
        self.port = self._server.server_port
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self):
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture(autouse=True)
def program_directory(home, monkeypatch, tmp_path_factory):
    """
    Keeps the downloaded programs for the next test
    """
    monkeypatch.setenv("FLAREDANTIC_HOME", str(tmp_path_factory.getbasetemp() / "live"))


@pytest.fixture
def site():
    site = Site()
    yield site
    site.close()


@pytest.fixture
def certificate(tmp_path):
    if not shutil.which("openssl"):
        pytest.skip("needs openssl to create a certificate")
    path = tmp_path / "certificate.pem"
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=localhost",
        "-keyout", str(path), "-out", str(tmp_path / "public.pem")
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    path.write_text(path.read_text() + (tmp_path / "public.pem").read_text())
    return path


def open_tunnel(port, provider, protocol=None, **options):
    """
    Start a tunnel, and show its log
    """
    started = time.monotonic()
    try:
        tunnel = background.start(port, provider, protocol, timeout=60, **options)
        print(f"\n{provider} {tunnel.protocol}: {tunnel.url} after {time.monotonic() - started:.1f}s")
        return tunnel
    finally:
        for tunnel in background.find(port):
            print("", *background.read_log(tunnel, 60), sep="\n    ")


def eventually(fetch):
    """
    Try until it works, as the name of a new tunnel takes a moment to be known everywhere
    """
    for attempt in range(12):
        try:
            result = fetch()
            print(f"    visited after {attempt} failed attempts")
            return result
        except (requests.RequestException, OSError) as e:
            error = e
            print(f"    attempt {attempt}: {type(e).__name__}: {str(e)[:200]}")
            time.sleep(5)
    raise error


def visit(url):
    response = requests.get(url, headers=HEADERS, timeout=20)
    response.raise_for_status()
    return response.text


def visit_address(address, context=None):
    """
    Visit a host:port, returns the answer and the certificate of the server
    """
    host, port = address.split(":")
    with socket.create_connection((host, int(port)), timeout=20) as connection:
        if context:
            connection = context.wrap_socket(connection, server_hostname=host)
        connection.sendall(f"GET / HTTP/1.0\r\nHost: {host}\r\n\r\n".encode())
        answer = b""
        while True:
            part = connection.recv(4096)
            if not part:
                return answer.decode(), connection.getpeercert(binary_form=True) if context else None
            answer += part


def is_open(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
        return True
    except OSError:
        return False


@pytest.mark.parametrize("provider", ["cloudflare", "pinggy", "localhost.run", "serveo"])
def test_http(site, provider):
    tunnel = open_tunnel(site.port, provider)
    assert tunnel.url.startswith("https://")
    assert eventually(lambda: visit(tunnel.url)) == site.secret
    assert background.start(site.port).url == tunnel.url


@pytest.mark.parametrize("provider", ["cloudflare", "pinggy"])
def test_https(certificate, provider):
    site = Site(certificate)
    try:
        tunnel = open_tunnel(site.port, provider, "https")
        assert eventually(lambda: visit(tunnel.url)) == site.secret
    finally:
        site.close()


@pytest.mark.parametrize("provider", ["bore", "pinggy"])
def test_tcp(site, provider):
    tunnel = open_tunnel(site.port, provider, "tcp")
    assert site.secret in eventually(lambda: visit_address(tunnel.url))[0]


def test_tls(certificate):
    site = Site(certificate)
    try:
        tunnel = open_tunnel(site.port, "pinggy", "tls")
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        answer, public_key = eventually(lambda: visit_address(tunnel.url, context))
        assert site.secret in answer
        # Nobody in between has decrypted it
        assert ssl.DER_cert_to_PEM_cert(public_key) in certificate.read_text().replace("\r\n", "\n")
    finally:
        site.close()


@pytest.mark.parametrize("provider", ["microsoft", "tailscale"])
def test_login_link(site, provider):
    if provider == "tailscale" and not os.path.exists("/proc/version"):
        pytest.skip("needs the Tailscale app here")
    with pytest.raises(ActionRequiredError) as error:
        open_tunnel(site.port, provider)
    print(error.value.action)
    assert error.value.action["type"] == "login" and error.value.action["url"].startswith("https://")


def test_own_bore_server(site, home):
    bore = BoreDownloader(background.store.flaredantic_home()).download()
    server = subprocess.Popen(
        [str(bore), "server", "--min-port", "20000", "--max-port", "20100", "--secret", "s3cret"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    try:
        time.sleep(1)
        tunnel = open_tunnel(site.port, "bore", server="127.0.0.1", secret="s3cret", remote_port=20042)
        assert tunnel.url == "127.0.0.1:20042"
        assert site.secret in visit_address(tunnel.url)[0]
        background.stop(tunnel)
        assert wait_for(lambda: not is_open(20042)), "the port is still public"
    finally:
        server.kill()
        server.wait()
