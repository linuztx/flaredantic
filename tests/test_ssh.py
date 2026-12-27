"""
Tunnels through the real ssh, to an SSH server of our own that forwards ports like the
providers do
"""
import asyncio
import re
import shutil
import sys
import threading

import pytest

from conftest import wait_for
from flaredantic import TunnelError
from flaredantic.base.ssh import SSHConfig, SSHTunnel
from servers import Site, is_open, visit_address

asyncssh = pytest.importorskip("asyncssh")
pytestmark = pytest.mark.skipif(not shutil.which("ssh"), reason="needs an SSH client")


class Server:
    """
    An SSH server where nobody has to log in
    """
    def __init__(self):
        self.forwards = True  # Whether it forwards ports
        self._sessions = []
        self._loop = asyncio.new_event_loop()
        threading.Thread(target=self._loop.run_forever, daemon=True).start()
        self._server = self._run(self._listen())
        self.port = self._server.get_port()

    def say(self, line):
        for session in self._sessions:
            self._loop.call_soon_threadsafe(session.stdout.write, f"{line}\n")

    def hang_up(self):
        for session in self._sessions:
            self._loop.call_soon_threadsafe(session.exit, 1)

    def close(self):
        async def close():
            self._server.close()
            await self._server.wait_closed()
        self._run(close())
        self._loop.call_soon_threadsafe(self._loop.stop)

    def _run(self, coroutine):
        return asyncio.run_coroutine_threadsafe(coroutine, self._loop).result(10)

    async def _listen(self):
        class Connection(asyncssh.SSHServer):
            def begin_auth(_, username):
                return False

            def server_requested(_, host, port):
                return self.forwards

        return await asyncssh.listen(
            "127.0.0.1", 0,
            server_factory=Connection,
            server_host_keys=[asyncssh.generate_private_key("ssh-ed25519")],
            process_factory=self._sessions.append
        )


@pytest.fixture
def server():
    server = Server()
    yield server
    server.close()


@pytest.fixture
def open_tunnel(server):
    """
    Creates tunnels through the server
    """
    class Tunnel(SSHTunnel):
        name = "test"
        protocols = ("tcp",)
        config_class = SSHConfig
        ssh_options = ()

        def _launch(self):
            return self._forward("someone@127.0.0.1", 0, port=server.port, options=self.ssh_options)

        def _parse_line(self, line):
            match = re.search(r"Allocated port (\d+) ", line)
            return f"127.0.0.1:{match.group(1)}" if match else None

    def open_tunnel(port, ssh_options=(), **options):
        tunnel = Tunnel(dict(options, port=port, verbose=True))
        tunnel.ssh_options = ssh_options
        return tunnel

    return open_tunnel


@pytest.mark.parametrize("address", ["127.0.0.1", "::1"])
def test_local_server(open_tunnel, address):
    # Development servers often listen on only one of the addresses of localhost
    try:
        site = Site(address)
    except OSError:
        pytest.skip(f"there is no {address} here")
    with site, open_tunnel(site.port, ["-v"]) as tunnel:  # If it goes wrong, -v tells why
        public_port = int(tunnel.tunnel_url.split(":")[1])
        for _ in range(2):
            assert site.secret in visit_address(tunnel.tunnel_url)
        tunnel.stop()
        assert wait_for(lambda: not is_open(public_port)), "the port is still public"


@pytest.mark.skipif(sys.platform == "win32", reason="ssh can't share connections on Windows")
def test_stop_with_shared_connections(open_tunnel, tmp_path, monkeypatch):
    # Some people have this in their ~/.ssh/config. The connection then outlives the ssh that opened it.
    monkeypatch.chdir(tmp_path)
    shared = ["-o", "ControlMaster=auto", "-o", "ControlPath=control", "-o", "ControlPersist=20"]
    with open_tunnel(8080, shared) as tunnel:
        public_port = int(tunnel.tunnel_url.split(":")[1])
        assert is_open(public_port)
    assert wait_for(lambda: not is_open(public_port), 5), "the port is still public"


def test_remembers_the_server(open_tunnel, tmp_path):
    # Windows has directories like this one for most people
    ssh_dir = tmp_path / "Jane Doe" / "ssh"
    with open_tunnel(8080, ssh_dir=ssh_dir):
        pass
    assert "ssh-ed25519" in (ssh_dir / "known_hosts").read_text()


def test_server_hangs_up(server, open_tunnel):
    with open_tunnel(8080) as tunnel:
        assert wait_for(lambda: server._sessions)
        server.say("Your time is up")
        server.hang_up()
        assert tunnel.wait(10)
        assert "Your time is up" in tunnel.failure


def test_server_does_not_forward(server, open_tunnel):
    server.forwards = False
    with pytest.raises(TunnelError, match="remote port forwarding failed"):
        open_tunnel(8080).start()
