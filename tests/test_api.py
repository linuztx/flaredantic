"""
What programs that use flaredantic rely on
"""
import threading
import time

import pytest

import flaredantic
from conftest import is_running, wait_for
from fakes import BORE, CLOUDFLARED, CLOUDFLARED_URL
from flaredantic import (
    CloudflaredError, DownloadError, FlareConfig, FlaredanticError, MicrosoftConfig, MicrosoftDownloadError,
    MicrosoftError, MicrosoftTunnelError, NotifyEvent, ServeoConfig, ServeoError, SSHError, TailscaleConfig,
    TailscaleDownloadError, TailscaleError, TailscaleTunnelError, TunnelError, TunnelManager, TunnelProvider,
    notifier, tunnel_manager
)

# As of 0.1.5
NAMES = [
    "FlareTunnel", "FlareConfig", "TunnelConfig", "ServeoTunnel", "ServeoConfig", "MicrosoftTunnel", "MicrosoftConfig",
    "TailscaleTunnel", "TailscaleConfig", "TunnelManager", "TunnelProvider", "tunnel_manager", "NotifyEvent",
    "NotifyData", "NotifyCallback", "Notifier", "notifier", "TunnelError", "DownloadError", "SSHError",
    "CloudflaredError", "ServeoError", "TailscaleError", "TailscaleDownloadError", "TailscaleTunnelError"
]


@pytest.fixture(autouse=True)
def stop_tunnel_manager():
    yield
    tunnel_manager.stop()


def test_names():
    assert set(NAMES) <= set(flaredantic.__all__)
    assert all(hasattr(flaredantic, name) for name in flaredantic.__all__)
    assert flaredantic.TunnelConfig is FlareConfig
    from flaredantic.base import BaseConfig, BaseDownloader, BaseTunnel  # noqa: F401
    from flaredantic.core import setup_logger  # noqa: F401
    from flaredantic.utils import cloudflared_installed, is_serveo_up, is_ssh_installed, is_termux  # noqa: F401


def test_errors():
    # Each can be caught by what went wrong, or by where it did
    assert issubclass(MicrosoftTunnelError, (MicrosoftError,)) and issubclass(MicrosoftTunnelError, TunnelError)
    assert issubclass(MicrosoftDownloadError, MicrosoftError) and issubclass(MicrosoftDownloadError, DownloadError)
    assert issubclass(TailscaleTunnelError, TailscaleError) and issubclass(TailscaleTunnelError, TunnelError)
    assert issubclass(TailscaleDownloadError, TailscaleError) and issubclass(TailscaleDownloadError, DownloadError)
    assert issubclass(ServeoError, TunnelError) and issubclass(SSHError, TunnelError)
    for error in (TunnelError, DownloadError, CloudflaredError, MicrosoftError, TailscaleError, ServeoError):
        assert issubclass(error, FlaredanticError)
        assert str(error("message")) == "message"


def test_positional_arguments(tmp_path):
    assert FlareConfig(8080, tmp_path, 60, True).verbose is True
    microsoft = MicrosoftConfig(8080, tmp_path, 60, True, "my-tunnel", False)
    assert (microsoft.tunnel_id, microsoft.device_login) == ("my-tunnel", False)
    serveo = ServeoConfig(8080, tmp_path, 60, True, tmp_path / "ssh", tmp_path / "hosts", True)
    assert (serveo.ssh_dir, serveo.known_host_file, serveo.tcp) == (tmp_path / "ssh", tmp_path / "hosts", True)
    tailscale = TailscaleConfig(8080, tmp_path, 60, True, "my-app", "key", True)
    assert (tailscale.hostname, tailscale.auth_key, tailscale.use_system) == ("my-app", "key", True)


def test_tunnel_manager(programs, events):
    programs.install("cloudflared", CLOUDFLARED)
    programs.install("bore", BORE)
    assert TunnelManager() is tunnel_manager
    assert (tunnel_manager.is_running, tunnel_manager.tunnel, tunnel_manager.provider) == (False, None, None)

    assert tunnel_manager.create_tunnel(TunnelProvider.CLOUDFLARE, FlareConfig(port=8080)) == CLOUDFLARED_URL
    assert (tunnel_manager.is_running, tunnel_manager.tunnel_url) == (True, CLOUDFLARED_URL)
    assert tunnel_manager.provider is TunnelProvider.CLOUDFLARE
    first = programs.calls()[0]["pid"]

    # Another one takes its place
    assert tunnel_manager.create_tunnel("bore", {"port": "5432", "verbose": False}) == "bore.pub:20010"
    assert not is_running(first)
    assert tunnel_manager.provider is TunnelProvider.BORE
    tunnel_manager.stop()
    assert (tunnel_manager.is_running, tunnel_manager.tunnel, tunnel_manager.provider) == (False, None, None)
    assert [event for event, _ in events].count("tunnel_stopped") == 2


def test_tunnel_manager_after_a_failure(programs):
    programs.install("cloudflared", "sys.exit(1)")
    with pytest.raises(TunnelError):
        tunnel_manager.create_tunnel("cloudflare", {"port": 8080})
    assert tunnel_manager.tunnel is None
    for provider, config in (("ngrok", {"port": 1}), ("cloudflare", {"port": 0}), ("cloudflare", {"port": 1, "x": 2})):
        with pytest.raises(ValueError):
            tunnel_manager.create_tunnel(provider, config)


def test_tunnel_manager_stop_while_starting(programs):
    programs.install("cloudflared", "run_until_stopped()")
    errors = []

    def create():
        try:
            tunnel_manager.create_tunnel("cloudflare", {"port": 8080})
        except TunnelError as e:
            errors.append(e.code)

    thread = threading.Thread(target=create)
    thread.start()
    assert wait_for(programs.calls)
    started = time.monotonic()
    tunnel_manager.stop()
    thread.join(10)
    assert errors == ["stopped"] and time.monotonic() - started < 5


def test_notifier(programs):
    programs.install("cloudflared", CLOUDFLARED)
    received = []

    def broken(data):
        raise RuntimeError

    def once(data):
        received.append(data)
        notifier.unsubscribe(once)

    for callback in (broken, once, once):
        tunnel_manager.subscribe(callback)
    try:
        tunnel_manager.create_tunnel("cloudflare", {"port": 8080})
    finally:
        tunnel_manager.unsubscribe(broken)
    assert [data.event for data in received] == [NotifyEvent.CREATING_TUNNEL]
