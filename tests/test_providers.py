"""
Each provider, with a fake of its program: how it is called, and what is made of its output
"""
import sys
import threading
import time

import pytest

from conftest import is_running, wait_for
from fakes import (
    BORE, CLOUDFLARED, CLOUDFLARED_CONNECTED, CLOUDFLARED_URL, CLOUDFLARED_URL_LINES, DEVTUNNEL, TAILSCALE, TAILSCALED
)
from flaredantic import (
    BoreTunnel, CloudflaredError, ConfigError, FlareTunnel, LocalhostRunTunnel, MicrosoftTunnel, MicrosoftTunnelError,
    PinggyTunnel, ServeoConfig, ServeoError, ServeoTunnel, SSHError, TailscaleTunnel, TailscaleTunnelError,
    TunnelError, TunnelProvider
)
from flaredantic.base import PROTOCOLS
from flaredantic.providers import PROVIDERS, get_provider, providers_for

linux_only = pytest.mark.skipif(sys.platform != "linux", reason="only on Linux there is a private Tailscale")


# -- Registry ---------------------------------------------------------------------------

def test_registry():
    assert sorted(PROVIDERS) == sorted(provider.value for provider in TunnelProvider)
    for name, tunnel in PROVIDERS.items():
        assert tunnel.name == name
        assert tunnel.protocols and set(tunnel.protocols) <= set(PROTOCOLS)
        config = tunnel.config_class(port=8080)
        assert tunnel.protocol_of(config) == tunnel.protocols[0], "the default protocol is the first one"
        assert get_provider(TunnelProvider(name)) is get_provider(name) is tunnel


def test_default_providers():
    # They must not need an account
    defaults = {protocol: providers_for(protocol)[0] for protocol in PROTOCOLS}
    assert defaults == {"http": FlareTunnel, "https": FlareTunnel, "tcp": PinggyTunnel, "tls": PinggyTunnel}
    assert not any(tunnel.needs_login for tunnel in defaults.values())
    assert get_provider(None) is FlareTunnel
    assert get_provider(None, "tcp") is PinggyTunnel


def test_unknown_provider_or_protocol():
    with pytest.raises(ConfigError, match="^Unknown provider: ngrok .available: cloudflare, "):
        get_provider("ngrok")
    with pytest.raises(ConfigError, match="^Unknown protocol: udp .available: http, https, tcp, tls"):
        get_provider(None, "udp")


# -- Cloudflare -------------------------------------------------------------------------

def test_cloudflare(programs, home):
    path = programs.install("cloudflared", CLOUDFLARED)
    with FlareTunnel({"port": 8080}) as tunnel:
        assert tunnel.tunnel_url == CLOUDFLARED_URL
        assert tunnel.binary_path == path
        assert tunnel.warnings == []
    config = home / "cloudflared.yml"
    assert programs.calls()[0]["args"] == [
        "tunnel", "--config", str(config), "--protocol", "auto", "--url", "http://localhost:8080"
    ]
    assert "no-autoupdate: true" in config.read_text()


def test_cloudflare_https(programs):
    programs.install("cloudflared", CLOUDFLARED)
    with FlareTunnel({"port": 8443, "protocol": "https"}):
        assert programs.calls()[0]["args"][-3:] == ["--url", "https://localhost:8443", "--no-tls-verify"]


@pytest.mark.skipif(sys.platform == "win32", reason="Termux is Linux")
def test_cloudflare_on_termux(programs, monkeypatch, tmp_path):
    package = programs.install("cloudflared", CLOUDFLARED, tmp_path / "package")
    programs.install("pkg", f"os.link({str(package)!r}, {str(programs.path / 'cloudflared')!r})", programs.path)
    monkeypatch.setenv("TERMUX_VERSION", "0.118")
    for _ in range(2):  # The second one finds it installed
        with FlareTunnel({"port": 8080}):
            pass
    assert [call["program"] for call in programs.calls()] == ["pkg", "cloudflared", "cloudflared"]
    args = programs.calls("cloudflared")[0]["args"]
    assert args[args.index("--protocol") + 1] == "http2"


def test_cloudflare_url_is_only_handed_out_once_connected(programs, tmp_path):
    connected = tmp_path / "connected"
    programs.install("cloudflared", f"""
{CLOUDFLARED_URL_LINES}
time.sleep(0.5)
open({str(connected)!r}, "w").close()
{CLOUDFLARED_CONNECTED}
run_until_stopped()
""")
    with FlareTunnel({"port": 8080}):
        assert connected.exists()


def test_cloudflare_url_is_only_handed_out_once_its_name_exists(programs, name_server):
    programs.install("cloudflared", CLOUDFLARED)
    name = CLOUDFLARED_URL[len("https://"):]
    name_server.exists = lambda asked: asked != name or name_server.asked.count(name) > 2
    with FlareTunnel({"port": 8080}) as tunnel:
        assert name_server.asked == ["trycloudflare.com", name, name, name]
        assert tunnel.warnings == []


def test_cloudflare_name_that_does_not_appear(programs, name_server, monkeypatch):
    programs.install("cloudflared", CLOUDFLARED)
    name_server.exists = lambda asked: asked == "trycloudflare.com"
    monkeypatch.setattr("flaredantic.tunnel.cloudflare.tunnel.NAME_TIMEOUT", 0.1)
    with FlareTunnel({"port": 8080}) as tunnel:
        assert tunnel.tunnel_url == CLOUDFLARED_URL
        assert "doesn't exist yet" in tunnel.warnings[0]


def test_cloudflare_name_that_can_not_be_seen(programs, name_server, monkeypatch):
    # The resolver of the network has answered. It would remember that the name is not there yet.
    programs.install("cloudflared", CLOUDFLARED)
    name_server.in_charge = False
    monkeypatch.setattr("flaredantic.tunnel.cloudflare.tunnel.USUAL_NAME_DELAY", 0.5)
    started = time.monotonic()
    with FlareTunnel({"port": 8080}) as tunnel:
        assert time.monotonic() - started >= 0.5
        assert "Could not check from this network" in tunnel.warnings[0]
    assert name_server.asked == ["trycloudflare.com"]


def test_stop_while_waiting_for_the_name(programs, name_server):
    programs.install("cloudflared", CLOUDFLARED)
    name_server.exists = lambda asked: asked == "trycloudflare.com"
    tunnel = FlareTunnel({"port": 8080})
    threading.Timer(1, tunnel.stop).start()
    with pytest.raises(CloudflaredError, match="Stopped before the tunnel was ready"):
        tunnel.start()
    assert tunnel.processes == []


def test_cloudflare_that_can_not_connect(programs):
    programs.install("cloudflared", f"""
{CLOUDFLARED_URL_LINES}
say('2026-12-27T00:56:28Z ERR Failed to dial a quic connection error="timeout: no recent network activity"')
run_until_stopped()
""")
    with pytest.raises(CloudflaredError, match="could not connect to Cloudflare in 1s: Failed to dial") as error:
        FlareTunnel({"port": 8080, "timeout": 1}).start()
    assert error.value.code == "timeout"
    assert "7844" in error.value.hint


def test_cloudflare_that_does_not_say_that_it_is_connected(programs):
    # In case a new version of cloudflared words it differently
    programs.install("cloudflared", CLOUDFLARED_URL_LINES + "run_until_stopped()")
    with FlareTunnel({"port": 8080, "timeout": 1}) as tunnel:
        assert tunnel.tunnel_url == CLOUDFLARED_URL
        assert "didn't confirm" in tunnel.warnings[0]


def test_cloudflare_failure(programs):
    programs.install("cloudflared", """
say('2026-12-27T00:56:27Z ERR Error unmarshaling QuickTunnel response: error code: 1015 error="invalid character" status_code="429 Too Many Requests"',
    'failed to unmarshal quick Tunnel from https://api.trycloudflare.com/tunnel: invalid character')
sys.exit(1)
""")
    with pytest.raises(CloudflaredError) as error:
        FlareTunnel({"port": 8080}).start()
    assert str(error.value) == ("cloudflared exited with code 1: failed to unmarshal quick Tunnel from "
                                "https://api.trycloudflare.com/tunnel: invalid character")
    assert "another provider" in error.value.hint


# -- Providers that use SSH -------------------------------------------------------------

def install_ssh(programs, *lines):
    programs.install("ssh", f"say(*{list(lines)!r})\nrun_until_stopped()", programs.path)
    programs.install("ssh-keygen", "open(args[args.index('-f') + 1], 'w').close()", programs.path)


def ssh_args(programs):
    """
    Get the destination of ssh with the command after it, and the -p and -R options
    """
    args = programs.calls("ssh")[0]["args"]
    start = next(index for index in range(1, len(args), 1) if not args[index].startswith("-") and args[index - 1] not in
                 ("-S", "-p", "-R", "-o", "-i"))
    forward = args[args.index("-R") + 1]
    if sys.platform == "win32":
        forward = forward.replace(":127.0.0.1:", ":localhost:")  # See SSHTunnel._local_host()
    return args[start:], args[args.index("-p") + 1], forward


@pytest.fixture
def serveo(monkeypatch):
    """
    Sets the port on which serveo can be reached, None if it is down
    """
    def set_port(port):
        monkeypatch.setattr("flaredantic.tunnel.serveo.tunnel.serveo_port", lambda: port)
    set_port(22)
    return set_port


@pytest.mark.parametrize("url", ["https://abc123.serveo.net", "https://a1b2-c3.serveousercontent.com"])
def test_serveo(programs, serveo, home, url):
    install_ssh(programs, "Warning: Permanently added 'serveo.net' (ED25519) to the list of known hosts.",
                f"\x1b[32mForwarding HTTP traffic from {url}\x1b[0m")
    with ServeoTunnel({"port": 8080}) as tunnel:
        assert tunnel.tunnel_url == url
        assert "after 10 minutes" in tunnel.warnings[0]
    assert ssh_args(programs) == (["serveo.net"], "22", "80:localhost:8080")
    args = programs.calls("ssh")[0]["args"]
    assert f'UserKnownHostsFile="{(home / "ssh" / "known_hosts").as_posix()}"' in args
    assert "ExitOnForwardFailure=yes" in args


@pytest.mark.parametrize("options", [{"tcp": True}, {"protocol": "tcp"}])
def test_serveo_tcp(programs, serveo, options):
    serveo(443)
    install_ssh(programs, "Allocated port 34567 for remote forward to localhost:5432")
    with ServeoTunnel({"port": 5432, **options}) as tunnel:
        assert tunnel.config.tcp and tunnel.protocol == "tcp"
        assert tunnel.tunnel_url == "serveousercontent.com:34567"
        assert "after 30 minutes" in tunnel.warnings[0]
    assert ssh_args(programs) == (["serveo.net"], "443", "0:localhost:5432")


def test_serveo_tcp_without_an_account(programs, serveo):
    programs.install(
        "ssh", "say('Error: remote port forwarding failed for listen port 0')\nsys.exit(255)", programs.path
    )
    with pytest.raises(ServeoError, match="exited with code 255: Error: remote port forwarding failed") as error:
        ServeoTunnel(ServeoConfig(port=5432, tcp=True)).start()
    assert "registered accounts" in error.value.hint


def test_serveo_that_is_down(programs, serveo):
    serveo(None)
    install_ssh(programs)
    with pytest.raises(ServeoError, match="^Serveo server is currently down$") as error:
        ServeoTunnel({"port": 8080}).start()
    assert error.value.code == "provider_unavailable"


@pytest.mark.parametrize("tunnel_class", [ServeoTunnel, LocalhostRunTunnel, PinggyTunnel])
def test_without_ssh(monkeypatch, tunnel_class):
    monkeypatch.setenv("PATH", "")
    with pytest.raises(SSHError, match="SSH client is not installed") as error:
        tunnel_class({"port": 8080}).start()
    assert error.value.code == "ssh_not_installed"


@pytest.mark.skipif(sys.platform == "win32", reason="select() doesn't work on pipes on Windows")
def test_input_of_ssh_stays_open(programs):
    # At the end of its input, ssh tells the server to close the session
    programs.install("ssh", """
import select
say("open, tunneled with tls termination, https://a.lhr.life" if not select.select([sys.stdin], [], [], 0.5)[0] else "closed")
run_until_stopped()
""", programs.path)
    with LocalhostRunTunnel({"port": 8080, "timeout": 5}) as tunnel:
        assert tunnel.tunnel_url == "https://a.lhr.life"


def test_localhost_run(programs):
    install_ssh(
        programs,
        "To set up and manage custom domains go to https://admin.localhost.run/",
        "** your connection id is 1.2.3.4:46176, please mention it if you send me a message about an issue. **",
        "b1c2d3.lhr.life tunneled with tls termination, https://b1c2d3.lhr.life",
        "create an account and add your key for a longer lasting domain name. see https://localhost.run/docs/forever-free/"
    )
    with LocalhostRunTunnel({"port": 8080}) as tunnel:
        assert tunnel.tunnel_url == "https://b1c2d3.lhr.life"
    assert ssh_args(programs) == (["nokey@localhost.run"], "22", "80:localhost:8080")


def test_localhost_run_gives_the_tunnel_a_new_domain(programs):
    programs.install("ssh", """
say("one.lhr.life tunneled with tls termination, https://one.lhr.life")
time.sleep(0.5)
say("two.lhr.life tunneled with tls termination, https://two.lhr.life")
run_until_stopped()
""", programs.path)
    with LocalhostRunTunnel({"port": 8080}) as tunnel:
        assert wait_for(lambda: tunnel.tunnel_url == "https://two.lhr.life")
        assert "new URL" in tunnel.warnings[0]


@pytest.mark.parametrize("options, destination, line, url", [
    ({}, ["http@free.pinggy.io"], "https://rnabc-1-2-3-4.a.free.pinggy.link", "https://rnabc-1-2-3-4.a.free.pinggy.link"),
    ({}, ["http@free.pinggy.io"], "https://ab-1-2.run.pinggy-free.link", "https://ab-1-2.run.pinggy-free.link"),
    ({"protocol": "https"}, ["http@free.pinggy.io", "x:localServerTls"], "https://ab.a.pinggy.online", "https://ab.a.pinggy.online"),
    ({"protocol": "tcp"}, ["tcp@free.pinggy.io"], "tcp://ab.a.free.pinggy.link:40123", "ab.a.free.pinggy.link:40123"),
    ({"protocol": "tls"}, ["tls@free.pinggy.io"], "tls://ab.a.free.pinggy.link", "ab.a.free.pinggy.link:443"),
    ({"protocol": "tcp", "token": "t0ken"}, ["t0ken+tcp@pro.pinggy.io"], "tcp://ab.a.pinggy.link:1234", "ab.a.pinggy.link:1234"),
])
def test_pinggy(programs, home, capfd, options, destination, line, url):
    lines = ["You are not authenticated.", "Your tunnel will expire in 60 minutes. Upgrade to Pinggy Pro: https://dashboard.pinggy.io",
             "http://ab-1-2.a.free.pinggy.link" if "protocol" not in options else "", line]
    install_ssh(programs, *lines)
    with PinggyTunnel({"port": 8080, "verbose": True, **options}) as tunnel:
        assert tunnel.tunnel_url == url
        assert "after 60 minutes" in tunnel.warnings[0]
    assert ssh_args(programs) == (destination, "443", "0:localhost:8080")
    args = programs.calls("ssh")[0]["args"]
    assert args[args.index("-i") + 1] == str(home / "ssh" / "id_ed25519")
    assert "t0ken" not in capfd.readouterr().err


def test_pinggy_gives_the_tunnel_two_addresses(programs):
    # Both work, so there is no need for anyone to change to the second one
    programs.install("ssh", """
say("https://typuu-1-2-3-4.run.pinggy-free.link", "https://wgaxd-1-2-3-4.free.pinggy.net")
time.sleep(0.2)
say("https://wgaxd-1-2-3-4.free.pinggy.net")
run_until_stopped()
""", programs.path)
    programs.install("ssh-keygen", "", programs.path)
    with PinggyTunnel({"port": 8080}) as tunnel:
        assert not wait_for(lambda: tunnel.warnings, 0.5)
        assert tunnel.tunnel_url == "https://typuu-1-2-3-4.run.pinggy-free.link"


def test_pinggy_token_from_the_environment(programs, monkeypatch):
    monkeypatch.setenv("PINGGY_TOKEN", "t0ken")
    install_ssh(programs, "https://ab.a.pinggy.link")
    with PinggyTunnel({"port": 8080}):
        assert ssh_args(programs)[0] == ["t0ken+http@pro.pinggy.io"]


# -- bore -------------------------------------------------------------------------------

def test_bore(programs):
    programs.install("bore", BORE)
    with BoreTunnel({"port": 5432}) as tunnel:
        assert tunnel.tunnel_url == "bore.pub:20010"
        assert tunnel.protocol == "tcp"
    assert programs.calls()[0]["args"] == ["local", "5432", "--to", "bore.pub"]


def test_bore_options(programs):
    programs.install("bore", BORE)
    with BoreTunnel({"port": 5432, "server": "secret.example", "remote_port": 4000, "secret": "s3cret"}) as tunnel:
        assert tunnel.tunnel_url == "secret.example:4000"
    call = programs.calls()[0]
    assert call["args"] == ["local", "5432", "--to", "secret.example", "--port", "4000"]
    assert call["secret"] == "s3cret", "not on the command line, which others can see"
    with pytest.raises(TunnelError, match="^bore exited with code 1: Error: server requires authentication"):
        BoreTunnel({"port": 5432, "server": "secret.example"}).start()


@pytest.fixture
def do_when_asked(tmp_path):
    """
    Has someone do what the tunnel asks for, one step after the other. A step is the type
    and URL of the request, and the file that tells the fake program that it is done.
    """
    def start(tunnel, *steps, delay=0):
        def do():
            try:
                for kind, url, file in steps:
                    assert wait_for(lambda: (tunnel.pending_action or {}).get("type") == kind), tunnel.pending_action
                    actions.append(tunnel.pending_action)
                    assert tunnel.pending_action["url"] == url
                    time.sleep(delay)
                    (tmp_path / f"programs.log.{file}").touch()
            except BaseException:
                tunnel.stop()  # Which waits for the user otherwise
                raise

        actions = []
        threads.append(threading.Thread(target=do))
        threads[-1].start()
        return actions

    threads = []
    yield start
    for thread in threads:
        thread.join()


# -- Microsoft --------------------------------------------------------------------------

def test_microsoft(programs, events, do_when_asked):
    programs.install("devtunnel", DEVTUNNEL)
    tunnel = MicrosoftTunnel({"port": 8080})
    actions = do_when_asked(tunnel, ("login", "https://github.com/login/device", "login"))
    with tunnel:
        assert tunnel.tunnel_url == "https://abc123-8080.euw.devtunnels.ms"
        assert tunnel.pending_action is None
    message = "Login required: https://github.com/login/device - Code: ABCD-1234"
    assert actions == [{
        "type": "login", "title": "Login required", "message": message,
        "url": "https://github.com/login/device", "code": "ABCD-1234"
    }]
    assert [text for _, text in events if "Log" in text] == [message, "Logged in to Microsoft Dev Tunnels"]
    assert [call["args"] for call in programs.calls()] == [
        ["user", "show"], ["user", "login", "-g", "-d"], ["user", "show"], ["show", "flaredantic"],
        ["create", "flaredantic"], ["port", "show", "flaredantic", "-p", "8080"],
        ["port", "create", "flaredantic", "-p", "8080", "--protocol", "http"],
        ["host", "flaredantic", "--allow-anonymous"]
    ]

    # The next one finds all of that there. The port of the first one is still in the tunnel.
    with MicrosoftTunnel({"port": 9090}) as other:
        assert other.tunnel_url == "https://abc123-9090.euw.devtunnels.ms"
        assert "Port 8080 is public as well" in other.warnings[0]
    assert ("info", "Already logged in to Microsoft Dev Tunnels") in events


def test_microsoft_https(programs, tmp_path):
    (tmp_path / "programs.log.login").touch()
    programs.install("devtunnel", DEVTUNNEL)
    for protocol in ("http", "https", "https"):
        with MicrosoftTunnel({"port": 8443, "protocol": protocol}):
            pass
    # A port keeps its protocol, so it has to be created again
    changes = [call["args"] for call in programs.calls() if call["args"][:2] in (["port", "create"], ["port", "delete"])]
    assert changes == [
        ["port", "create", "flaredantic", "-p", "8443", "--protocol", "http"],
        ["port", "delete", "flaredantic", "-p", "8443"],
        ["port", "create", "flaredantic", "-p", "8443", "--protocol", "https"]
    ]


def test_microsoft_tunnel_id_of_someone_else(programs, tmp_path):
    for name in ("login", "taken"):
        (tmp_path / f"programs.log.{name}").write_text("flaredantic theirs")
    programs.install("devtunnel", DEVTUNNEL)
    for _ in range(2):
        with MicrosoftTunnel({"port": 8080}) as tunnel:
            assert tunnel.tunnel_url == "https://abc123-8080.euw.devtunnels.ms"
    hosted = [call["args"][1] for call in programs.calls() if call["args"][0] == "host"]
    assert hosted[0].startswith("flaredantic-") and hosted[0] == hosted[1], "the same one every time"

    with pytest.raises(MicrosoftTunnelError, match="^Failed to create tunnel: .* Conflict with existing") as error:
        MicrosoftTunnel({"port": 8080, "tunnel_id": "theirs"}).start()
    assert "-o tunnel_id=ID" in error.value.hint


@linux_only
@pytest.mark.parametrize("variable, expected", [("HOME", ".local/share"), ("XDG_DATA_HOME", ".")])
def test_microsoft_login_is_not_saved_in_the_project(programs, tmp_path, monkeypatch, variable, expected):
    # Without that directory, devtunnel puts it in the current one
    (tmp_path / "programs.log.login").touch()
    programs.install("devtunnel", DEVTUNNEL)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setenv(variable, str(tmp_path / "user"))
    with MicrosoftTunnel({"port": 8080}):
        assert (tmp_path / "user" / expected).is_dir()


def test_microsoft_login_in_the_browser(programs, tmp_path, events):
    (tmp_path / "programs.log.login").touch()
    programs.install("devtunnel", DEVTUNNEL)
    with MicrosoftTunnel({"port": 8080, "device_login": False}):
        pass
    assert programs.calls()[1]["args"] == ["user", "login", "-g"]
    assert ("info", "Waiting for the login in the browser...") in events


def test_microsoft_login_failure(programs):
    programs.install("devtunnel", "say('Response status code does not indicate success: 403 (Forbidden).')\nsys.exit(1)")
    with pytest.raises(MicrosoftTunnelError, match="login failed or not completed: Response status code") as error:
        MicrosoftTunnel({"port": 8080}).start()
    assert error.value.code == "login_failed"


def test_login_that_does_not_respond(programs):
    programs.install("devtunnel", "if args[1] == 'show': sys.exit(3)\nrun_until_stopped()")
    with pytest.raises(MicrosoftTunnelError, match="^Microsoft Dev Tunnels didn't respond in 1s$") as error:
        MicrosoftTunnel({"port": 8080, "timeout": 1}).start()
    assert error.value.code == "timeout"


# -- Tailscale --------------------------------------------------------------------------

def install_tailscale(programs):
    programs.install("tailscale", TAILSCALE, programs.home / "tailscale")
    programs.install("tailscaled", TAILSCALED, programs.home / "tailscale")


LOGIN_STEP = ("login", "https://login.tailscale.com/a/abc123", "login")
APPROVAL_STEP = ("approve_machine", "https://login.tailscale.com/admin", "approved")
FUNNEL_STEP = ("enable_funnel", "https://login.tailscale.com/f/funnel?node=abc", "funnel")


@linux_only
def test_tailscale(programs, events, do_when_asked):
    install_tailscale(programs)
    tunnel = TailscaleTunnel({"port": 8080, "hostname": "my-app"})
    do_when_asked(tunnel, LOGIN_STEP, FUNNEL_STEP)
    with tunnel:
        assert tunnel.tunnel_url == "https://flaredantic.tail1234.ts.net"
        assert tunnel.pending_action is None
        assert "up to 10 minutes" in tunnel.warnings[0]
        pids = [process.pid for process in tunnel.processes]
        assert len(pids) == 2
    assert not any(map(is_running, pids))
    calls = [call["args"][1:] for call in programs.calls("tailscale")]
    assert ["up", "--reset", "--hostname=my-app"] in calls
    assert ["funnel", "http://localhost:8080"] in calls
    assert programs.calls("tailscaled")[0]["args"][0] == "--tun=userspace-networking"

    # Now everything is set up, and the certificate is there
    with TailscaleTunnel({"port": 8443, "protocol": "https"}) as again:
        assert again.warnings == []
    assert ["funnel", "https+insecure://localhost:8443"] in [call["args"][1:] for call in programs.calls("tailscale")]
    assert ("info", "Already logged in to Tailscale") in events


@linux_only
def test_tailscale_with_all_steps(programs, events, tmp_path, monkeypatch, do_when_asked):
    # An admin has to let the machine in, and tailscale doesn't wait until Funnel is enabled
    monkeypatch.setattr("flaredantic.base.tunnel.TRY_AGAIN_AFTER", 0.1)
    for name in ("approval", "exits", "cert"):
        (tmp_path / f"programs.log.{name}").touch()
    install_tailscale(programs)
    tunnel = TailscaleTunnel({"port": 8080})
    do_when_asked(tunnel, LOGIN_STEP, APPROVAL_STEP, FUNNEL_STEP, delay=1)
    with tunnel:
        assert tunnel.tunnel_url == "https://flaredantic.tail1234.ts.net"
        assert tunnel.pending_action is None
    asked = [message for _, message in events if "https://login" in message]
    assert asked == [
        "Login required: https://login.tailscale.com/a/abc123",
        "Approve this machine in the admin console of Tailscale: https://login.tailscale.com/admin",
        "Enable Tailscale Funnel: https://login.tailscale.com/f/funnel?node=abc"
    ], "each of them once"
    assert len([call for call in programs.calls("tailscale") if call["args"][1] == "funnel"]) > 2


@linux_only
def test_tailscale_without_a_link(programs, tmp_path):
    for name in ("login", "forbidden"):
        (tmp_path / f"programs.log.{name}").touch()
    install_tailscale(programs)
    with pytest.raises(TailscaleTunnelError, match="Funnel is not enabled on your tailnet. Only an admin can"):
        TailscaleTunnel({"port": 8080}).start()


@linux_only
def test_tailscale_auth_key(programs, tmp_path, monkeypatch, capfd):
    for name in ("funnel", "cert"):
        (tmp_path / f"programs.log.{name}").touch()
    install_tailscale(programs)
    monkeypatch.setenv("TS_AUTHKEY", "tskey-1")
    with TailscaleTunnel({"port": 8080, "verbose": True}):
        pass
    assert any("--authkey=tskey-1" in call["args"] for call in programs.calls("tailscale"))
    assert "tskey-1" not in capfd.readouterr().err


@linux_only
def test_tailscale_stop_while_waiting_for_the_user(programs):
    install_tailscale(programs)
    tunnel = TailscaleTunnel({"port": 8080, "timeout": 1})
    threading.Timer(2, tunnel.stop).start()  # Later than the timeout, which is not for the user
    with pytest.raises(TailscaleTunnelError) as error:
        tunnel.start()
    assert error.value.code == "stopped"


def test_installed_tailscale(programs, tmp_path):
    for name in ("login", "funnel", "cert"):
        (tmp_path / f"programs.log.{name}").touch()
    programs.install("tailscale", TAILSCALE, programs.path)
    with TailscaleTunnel({"port": 8080, "use_system": True}) as tunnel:
        assert tunnel.tunnel_url == "https://flaredantic.tail1234.ts.net"
    commands = [call["args"][0] for call in programs.calls()]
    assert "up" not in commands, "the user's own settings are left alone"


def test_tailscale_that_is_not_installed(monkeypatch):
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr("flaredantic.tunnel.tailscale.tunnel.SYSTEM_CLI_PATHS", {})
    with pytest.raises(TailscaleTunnelError, match="not installed") as error:
        TailscaleTunnel({"port": 8080, "use_system": True}).start()
    assert error.value.code == "not_installed"
