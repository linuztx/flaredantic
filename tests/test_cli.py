"""
The flare command as scripts and agents see it: output, exit codes, what is left running
"""
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time

import pytest

import flaredantic
from conftest import is_running, wait_for
from fakes import (
    BORE, CLOUDFLARED, CLOUDFLARED_CONNECTED, CLOUDFLARED_URL, CLOUDFLARED_URL_LINES, DEVTUNNEL, TAILSCALE, TAILSCALED
)
from flaredantic import background, cli

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="there are no such signals on Windows")
linux_only = pytest.mark.skipif(sys.platform != "linux", reason="only on Linux there is a private Tailscale")

FLARE = [sys.executable, "-m", "flaredantic"]
# Serveo is asked whether it is up, which is not what is tested here
FLARE_WITH_SERVEO = [
    sys.executable, "-c",
    "import flaredantic.tunnel.serveo.tunnel as serveo; serveo.serveo_port = lambda: 22\n"
    "from flaredantic.cli import main; main()"
]


def flare(*args, timeout=60, **options):
    """
    Run a command to its end
    """
    return subprocess.run(
        [*FLARE, *map(str, args)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        encoding="utf-8", timeout=timeout, **options
    )


def flare_json(*args, exit_code=0):
    result = flare(*args, "--json")
    assert (result.returncode, result.stderr) == (exit_code, "")
    assert result.stdout.count("\n") == 1
    return json.loads(result.stdout)


class Running:
    """
    A flare command that goes on until it is stopped
    """
    def __init__(self, *args, command=FLARE, **options):
        options.setdefault("stdout", subprocess.PIPE)
        self.process = subprocess.Popen([*command, *map(str, args)], stderr=subprocess.STDOUT, encoding="utf-8", **options)
        self.output = ""
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self):
        for line in self.process.stdout:
            self.output += line

    def wait_for(self, text):
        assert wait_for(lambda: text in self.output, 20), self.output

    def end(self, signum=None):
        """
        Wait for its end, after sending it a signal. Returns the exit code.
        """
        if signum is not None:
            self.process.send_signal(signum)
        code = self.process.wait(timeout=20)
        self._reader.join(5)
        return code


class RunningOnTerminal(Running):
    """
    The same for someone at a terminal, or an agent that uses one
    """
    def __init__(self, *args, **options):
        import pty
        self._terminal, end = pty.openpty()
        super().__init__(*args, stdout=end, **options)
        os.close(end)

    def _read(self):
        try:
            while True:
                data = os.read(self._terminal, 1000)
                if not data:
                    break
                self.output += data.decode().replace("\r\n", "\n")
        except OSError:
            pass  # Its end, on Linux
        os.close(self._terminal)


@pytest.fixture
def running():
    started = []

    def start(*args, on_terminal=False, **options):
        started.append((RunningOnTerminal if on_terminal else Running)(*args, **options))
        return started[-1]

    yield start
    for command in started:
        if command.process.poll() is None:
            command.process.kill()
            command.process.wait()


@pytest.fixture
def web_server():
    """
    The port of a server that accepts connections
    """
    with socket.create_server(("127.0.0.1", 0)) as server:
        yield server.getsockname()[1]


# -- start ------------------------------------------------------------------------------

def test_start(programs, web_server):
    programs.install("cloudflared", CLOUDFLARED)
    result = flare("start", web_server)
    assert (result.returncode, result.stdout) == (0, f"{CLOUDFLARED_URL}\n")
    assert result.stderr == f"Running in the background. To stop it: flare stop cloudflare-{web_server}\n"
    again = flare("start", web_server)
    assert (again.returncode, again.stdout) == (0, result.stdout)
    assert again.stderr.startswith("Already running in the background. To stop it: ")
    assert "--ttl only has an effect on a new one" in flare("start", web_server, "--ttl", "5m").stderr
    assert len(programs.calls()) == 1


def test_start_with_ttl(programs, web_server):
    programs.install("cloudflared", CLOUDFLARED)
    for state in ("Running", "Already running"):
        result = flare("start", web_server, "--ttl", "2h")
        assert result.stderr == f"{state} in the background, ends in 2h. To stop it: flare stop cloudflare-{web_server}\n"
    assert flare("list").stdout.splitlines()[1].split()[-1] == "2h"
    expires_at = flare_json("list")["tunnels"][0]["expires_at"]
    assert f"ends:       in 2h ({expires_at})\n" in flare("status", web_server).stdout


@pytest.mark.parametrize("seconds, text", [
    (-5, "0s"), (45, "45s"), (90, "90s"), (5 * 60 - 2, "5m"), (3600, "1h"), (2 * 3600 + 300, "2h5m"),
    (24 * 3600, "1d"), (26 * 3600 + 60, "1d2h1m")
])
def test_time_until(seconds, text):
    assert cli._time_until(background.store.timestamp(time.time() + seconds + 0.5)) == text


def test_start_json(programs, web_server):
    programs.install("cloudflared", CLOUDFLARED)
    tunnel = flare_json("start", web_server, "--ttl", "1h30m", "--name", "app")
    assert tunnel == {
        "name": "app", "status": "running", "url": CLOUDFLARED_URL, "port": web_server, "protocol": "http",
        "provider": "cloudflare", "started_at": tunnel["started_at"], "expires_at": tunnel["expires_at"],
        "warnings": [], "action": None, "error": None, "reused": False
    }
    assert tunnel["expires_at"] > tunnel["started_at"]
    assert flare_json("start", web_server) == dict(tunnel, reused=True)


def test_start_without_a_server(programs):
    programs.install("cloudflared", CLOUDFLARED)
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
    warning = f"Nothing is listening on port {port}, visitors get an error until something is"
    result = flare("start", port)
    assert result.returncode == 0
    assert f"Warning: {warning}\n" in result.stderr
    assert flare_json("start", port)["warnings"] == [warning]
    assert f"warning:    {warning}\n" in flare("status", port).stdout
    assert flare("list").stderr == f"Warning: {warning}\n"
    for command in (["status", port], ["list"]):
        assert flare_json(*command)["tunnels"][0]["warnings"] == [warning]


def test_start_tcp_leaves_the_server_alone(programs):
    # Something like nc -l takes one connection, which should be the visitor's
    programs.install("bore", BORE)
    with socket.create_server(("127.0.0.1", 0)) as server:
        result = flare("start", server.getsockname()[1], "--provider", "bore")
        assert (result.returncode, result.stdout) == (0, "bore.pub:20010\n")
        server.settimeout(0.2)
        with pytest.raises(OSError):
            server.accept()


def test_start_options(programs):
    programs.install("bore", BORE)
    result = flare("start", 5432, "--provider", "bore", "-o", "remote-port=4000", "-o", "server=my.example")
    assert result.stdout == "my.example:4000\n"
    assert programs.calls()[0]["args"] == ["local", "5432", "--to", "my.example", "--port", "4000"]


def test_start_failure(programs):
    programs.install("cloudflared", "say('no luck today')\nsys.exit(1)")
    result = flare("start", 8080)
    assert (result.returncode, result.stdout) == (1, "")
    assert result.stderr == (
        "Error: cloudflared exited with code 1: no luck today\n"
        "Another provider may work: pinggy, localhost.run, serveo. To see the log: flare logs cloudflare-8080\n"
    )
    assert flare_json("start", 8080, exit_code=1)["error"]["code"] == "tunnel_failed"
    assert "no luck today" in flare("logs", 8080).stdout
    status = flare("status", 8080)
    assert status.returncode == 1
    assert "error:      cloudflared exited with code 1: no luck today" in status.stdout
    assert flare("stop", 8080).stdout == "cloudflare-8080 was not running any more\n"


LOGIN_REQUEST = """\
Login required. Open this link in a browser and enter the code ABCD-1234:

  https://github.com/login/device

Once the user has done that, run this again. It prints the public URL, or the link for the next step:

  flare start 8080 --provider microsoft --ttl 86400
"""


def test_start_that_needs_a_login(programs, tmp_path):
    programs.install("devtunnel", DEVTUNNEL)
    result = flare("start", 8080, "--provider", "microsoft", "--ttl", "1d")
    assert (result.returncode, result.stdout, result.stderr) == (4, "", LOGIN_REQUEST)
    again = flare("start", 8080, "--tunnel", "microsoft", "--ttl", "1d", "-t", 1)
    assert (again.returncode, again.stderr) == (4, f"Still to do: {LOGIN_REQUEST}")

    tunnel = flare_json("start", 8080, "--provider", "microsoft", "-t", 1, exit_code=4)
    assert tunnel["status"] == "action_required"
    assert tunnel["action"] == {
        "type": "login", "title": "Login required", "url": "https://github.com/login/device", "code": "ABCD-1234",
        "message": "Login required: https://github.com/login/device - Code: ABCD-1234"
    }
    assert tunnel["hint"].startswith("The user has not done that yet. Once the user has done that, run this again.")
    assert tunnel["hint"].endswith(": flare start 8080 --provider microsoft --json")
    status = flare("status", 8080)
    assert status.returncode == 4
    assert (
        "to do:      Login required, open the link in a browser\n"
        "link:       https://github.com/login/device\n"
        "code:       ABCD-1234\n"
    ) in status.stdout
    waiting = "microsoft-8080 waits for a link to be opened, see flare status microsoft-8080\n"
    assert flare("list").stderr == waiting

    (tmp_path / "programs.log.login").touch()
    result = flare("start", 8080, "--provider", "microsoft", "--ttl", "1d")
    assert (result.returncode, result.stdout) == (0, "https://abc123-8080.euw.devtunnels.ms\n")
    assert "in the background, ends in 1d." in result.stderr and "--ttl" not in result.stderr


def test_start_verbose(programs, web_server):
    programs.install("cloudflared", CLOUDFLARED)
    result = flare("start", web_server, "-v")
    assert result.stdout == f"{CLOUDFLARED_URL}\n"
    assert "[DEBUG] 2026-12-27T00:56:23Z INF Requesting new quick Tunnel" in result.stderr
    assert "[DEBUG]" not in flare("start", web_server, "--verbose").stderr, "that has happened long ago"


@linux_only
def test_start_with_several_steps(programs, home, tmp_path):
    programs.install("tailscale", TAILSCALE, home / "tailscale")
    programs.install("tailscaled", TAILSCALED, home / "tailscale")
    (tmp_path / "programs.log.cert").touch()
    command = ["start", 8080, "--provider", "tailscale", "-o", "hostname=my-app"]
    for title, link, file in (
        ("Login required", "https://login.tailscale.com/a/abc123", "login"),
        ("Enable Tailscale Funnel", "https://login.tailscale.com/f/funnel?node=abc", "funnel")
    ):
        result = flare(*command)
        assert result.returncode == 4
        assert result.stderr.startswith(f"{title}. Open this link in a browser:\n\n  {link}\n\n")
        assert result.stderr.endswith("\n\n  flare start 8080 --provider tailscale -o hostname=my-app\n")
        (tmp_path / f"programs.log.{file}").touch()
    assert flare(*command).stdout == "https://flaredantic.tail1234.ts.net\n"


@posix_only
def test_start_on_a_terminal(programs, running):
    # An agent can't show the link to the user as long as the command is running
    programs.install("devtunnel", DEVTUNNEL)
    command = running("start", 8080, "--provider", "microsoft", "--ttl", "1d", on_terminal=True)
    assert command.end() == 4
    assert command.output.endswith(LOGIN_REQUEST) and "Waiting" not in command.output


@posix_only
def test_start_and_wait_on_a_terminal(programs, tmp_path, running):
    programs.install("devtunnel", DEVTUNNEL)
    command = running("start", 8080, "--provider", "microsoft", "--wait", on_terminal=True)
    command.wait_for("Waiting until that is done...")
    assert "Login required. Open this link in a browser and enter the code ABCD-1234:\n\n  https://github" in command.output
    (tmp_path / "programs.log.login").touch()
    assert command.end() == 0
    after = command.output.partition("Waiting until that is done...")[2]
    assert "https://abc123-8080.euw.devtunnels.ms\n" in after and "Login required" not in after


def test_start_and_wait(programs, tmp_path, running):
    programs.install("devtunnel", DEVTUNNEL)
    command = running("start", 8080, "--provider", "microsoft", "--wait", "--json")
    command.wait_for("https://github.com/login/device\n")
    assert "Waiting" not in command.output
    (tmp_path / "programs.log.login").touch()
    assert command.end() == 0
    assert json.loads(command.output.splitlines()[-1])["url"] == "https://abc123-8080.euw.devtunnels.ms"


def test_command_to_repeat():
    args = cli._create_parser().parse_args([
        "start", "8080", "--tunnel", "tailscale", "--name", "app", "-o", "auth-key=tskey-1", "-o", "bin_dir=/my dir", "--json"
    ])
    command = cli._command_to_repeat(args, background.BackgroundTunnel("app", "tailscale", "http", 8080))
    assert command.startswith("flare start 8080 --provider tailscale --name app -o ")
    assert "tskey-1" not in command
    if sys.platform != "win32":
        assert command.endswith("-o 'bin_dir=/my dir' --json")


@posix_only
def test_ctrl_c_while_starting(programs, running):
    programs.install("cloudflared", "run_until_stopped()")
    command = running("start", 8080)
    assert wait_for(programs.calls)
    assert command.end(signal.SIGINT) == 130
    assert command.output == ""
    assert background.list_tunnels() == []


# -- The other commands -----------------------------------------------------------------

def test_list_and_stop(programs):
    programs.install("cloudflared", CLOUDFLARED)
    programs.install("bore", BORE)
    assert flare("list").stderr == "No tunnels are running\n"
    assert flare_json("list") == {"tunnels": []}
    background.start(8080, ttl=3600)
    background.start(5432, "bore", name="db")
    listed = flare("list")
    assert [line.split()[:4] for line in listed.stdout.splitlines()] == [
        ["NAME", "PORT", "STATUS", "URL"],
        ["cloudflare-8080", "8080", "running", CLOUDFLARED_URL],
        ["db", "5432", "running", "bore.pub:20010"]
    ]
    assert [tunnel["name"] for tunnel in flare_json("list")["tunnels"]] == ["cloudflare-8080", "db"]

    status = flare_json("status", 5432)
    assert [tunnel["url"] for tunnel in status["tunnels"]] == ["bore.pub:20010"]
    assert "status:     running\nurl:        bore.pub:20010\nlocal port: 5432 (tcp)\n" in flare("status", "db").stdout

    result = flare("stop", CLOUDFLARED_URL, "nope")
    assert (result.returncode, result.stdout) == (3, "Stopped cloudflare-8080\n")
    assert result.stderr == "Error: No tunnel for nope\nRunning: db\n"
    assert flare_json("stop", "db") == {"stopped": ["db"]}
    assert background.list_tunnels() == []


def test_stop_all(programs):
    programs.install("cloudflared", CLOUDFLARED)
    for port in (8080, 9090):
        background.start(port)
    assert flare("stop", "--all").stdout == "Stopped cloudflare-8080\nStopped cloudflare-9090\n"
    nothing = flare("stop", "--all")
    assert (nothing.returncode, nothing.stdout, nothing.stderr) == (0, "", "No tunnels are running\n")
    assert flare_json("stop", "--all") == {"stopped": []}


@pytest.mark.parametrize("command", ["stop", "status", "logs"])
def test_no_such_tunnel(command):
    result = flare(command, 8080)
    assert (result.returncode, result.stdout) == (3, "")
    assert result.stderr == "Error: No tunnel for 8080\nNo tunnels are running\n"


def test_logs(programs):
    programs.install("cloudflared", CLOUDFLARED)
    background.start(8080)
    lines = flare("logs", 8080, "-n", 2).stdout.splitlines()
    assert len(lines) == 2
    assert flare_json("logs", 8080, "-n", 2) == {"name": "cloudflare-8080", "lines": lines}


def test_providers():
    lines = flare("providers").stdout.splitlines()
    assert lines[1].split()[:5] == ["cloudflare", "http,", "https", "no", "no"]  # No login, "no time limit"
    providers = {provider["name"]: provider for provider in flare_json("providers")["providers"]}
    assert [line.split()[0] for line in lines[1:]] == list(providers)
    assert providers["bore"] == {
        "name": "bore", "protocols": ["tcp"], "needs_login": False, "notes": providers["bore"]["notes"],
        "options": {"server": "bore.pub", "remote_port": 0, "secret": None}
    }


def test_help():
    result = flare("--help")
    assert result.returncode == 0 and "exit codes:" in result.stdout
    assert flare("start", "--help").stdout.startswith("usage: flare start [-h]")
    assert flare("--version").stdout == f"flaredantic {flaredantic.__version__}\n"
    nothing = flare()
    assert (nothing.returncode, nothing.stdout) == (2, "") and "exit codes:" in nothing.stderr


@pytest.mark.parametrize("args, message", [
    (["8080"], "Unknown command: 8080. Did you mean: flare start 8080"),
    (["start"], "the following arguments are required: PORT"),
    (["start", "x"], "argument PORT: invalid port: 'x' (must be 1 to 65535)"),
    (["start", "70000"], "argument PORT: invalid port: '70000' (must be 1 to 65535)"),
    (["start", "80", "--ttl", "soon"], "argument --ttl: invalid time: 'soon' (use e.g. 90s, 15m, 2h or 1d)"),
    (["start", "80", "--ttl", "0"], "argument --ttl: invalid time: '0' (use e.g. 90s, 15m, 2h or 1d)"),
    (["start", "80", "--provider", "bore", "--protocol", "http"], "bore doesn't support http (it supports tcp)"),
    (["start", "80", "--name", "1"], "Invalid name: 1 (use letters, digits, '.', '_' and '-', but not only digits)"),
    (["start", "80", "-o", "port=1"], "cloudflare has no option port (it has bin_dir)"),
    (["start", "80", "-o", "x"], "Invalid option: x (must be KEY=VALUE)"),
    (["start", "80", "--provider", "bore", "-o", "remote_port=x"], "Invalid remote_port: 'x' (must be a number)"),
    (["stop"], "Say which tunnels to stop: by name, port or URL, or --all"),
    (["stop", "80", "--all"], "Say which tunnels to stop: by name, port or URL, or --all"),
    (["--port", "80", "start", "80"], "--port, --tunnel and --tcp are for flare without a command"),
    (["--tunnel", "serveo"], "the following arguments are required: COMMAND or -p/--port"),
])
def test_wrong_usage(capsys, args, message):
    assert cli.run(args) == cli.EXIT_USAGE
    output = capsys.readouterr()
    assert output.out == "" and output.err.startswith(f"Error: {message}\n"), output.err
    if args[0] in ("start", "stop"):
        assert cli.run([*args, "--json"]) == cli.EXIT_USAGE
        error = json.loads(capsys.readouterr().out)["error"]
        assert error["message"] == message and error["code"]


@pytest.mark.parametrize("text, seconds", [("90", 90), ("90s", 90), ("15m", 900), ("2h", 7200), ("1d", 86400), ("1h30m", 5400)])
def test_duration(text, seconds):
    assert cli._duration(text) == seconds


@posix_only
def test_output_that_nobody_reads():
    reader, writer = os.pipe()
    os.close(reader)
    result = subprocess.run([*FLARE, "providers"], stdout=writer, stderr=subprocess.PIPE, encoding="utf-8")
    os.close(writer)
    assert (result.returncode, result.stderr) == (1, "")


def test_home_that_can_not_be_written(tmp_path):
    (tmp_path / "file").touch()
    environment = dict(os.environ, FLAREDANTIC_HOME=str(tmp_path / "file"))
    result = flare("start", 8080, env=environment)
    assert result.returncode == 1 and result.stderr.startswith("Error: ") and "Traceback" not in result.stderr
    assert flare("list", env=environment).stderr == "No tunnels are running\n"


# -- In the foreground ------------------------------------------------------------------

LEGACY = ["--port", "8080"]
FOREGROUND = ["start", "8080", "--foreground"]


@posix_only
@pytest.mark.parametrize("args", [LEGACY, FOREGROUND], ids=["legacy", "foreground"])
@pytest.mark.parametrize("signum", ["SIGINT", "SIGTERM", "SIGHUP"])
def test_signal_stops_the_tunnel(programs, running, args, signum):
    programs.install("cloudflared", CLOUDFLARED)
    command = running(*args, preexec_fn=lambda: signal.signal(signal.SIGHUP, signal.SIG_DFL))
    command.wait_for("Tunnel is running! Press Ctrl+C to stop." if args is LEGACY else f"\n{CLOUDFLARED_URL}\n")
    assert background.list_tunnels() == []
    assert command.end(getattr(signal, signum)) == 0, command.output
    assert not is_running(programs.calls()[0]["pid"])


@posix_only
def test_nohup(programs, running):
    programs.install("cloudflared", CLOUDFLARED)
    command = running(*LEGACY, preexec_fn=lambda: signal.signal(signal.SIGHUP, signal.SIG_IGN))
    command.wait_for("Tunnel is running!")
    command.process.send_signal(signal.SIGHUP)
    assert not wait_for(lambda: command.process.poll() is not None, 1)
    assert command.end(signal.SIGTERM) == 0


@posix_only
def test_signal_while_starting(programs, running):
    programs.install("cloudflared", "run_until_stopped()")
    command = running(*LEGACY)
    assert wait_for(programs.calls)
    assert command.end(signal.SIGTERM) == 0, command.output
    assert not is_running(programs.calls()[0]["pid"])


@pytest.mark.parametrize("args", [LEGACY, FOREGROUND], ids=["legacy", "foreground"])
def test_tunnel_that_ends_by_itself(programs, running, args):
    programs.install("cloudflared", f"""
{CLOUDFLARED_URL_LINES}
{CLOUDFLARED_CONNECTED}
time.sleep(1)
say("lost the connection")
sys.exit(1)
""")
    command = running(*args)
    assert command.end() == 1
    assert ("Error: Cloudflare tunnel stopped unexpectedly: cloudflared exited with code 1: lost the connection"
            in command.output)


def test_legacy_output(programs, running):
    programs.install("cloudflared", CLOUDFLARED)
    command = running("-p", 8080, "-t", 20, "-v", stdout=subprocess.PIPE)
    command.wait_for("\nTunnel is running! Press Ctrl+C to stop.\n")
    assert f"[INFO] Tunnel URL: {CLOUDFLARED_URL}\n" in command.output
    assert "[DEBUG]" in command.output
    command.end(signal.SIGTERM)
    if sys.platform == "win32":  # It had no chance to clean up
        os.kill(programs.calls()[0]["pid"], signal.SIGTERM)


def test_legacy_failure(programs):
    programs.install("cloudflared", "say('no luck today')\nsys.exit(1)")
    result = flare(*LEGACY)
    assert (result.returncode, result.stdout) == (1, "")
    assert result.stderr.endswith("Error: cloudflared exited with code 1: no luck today\n")


def test_legacy_tcp(programs, running):
    programs.install("ssh", """
say("Allocated port 34567 for remote forward to localhost:5432")
run_until_stopped()
""", programs.path)
    command = running("--port", 5432, "--tcp", "--tunnel", "cloudflare", command=FLARE_WITH_SERVEO)
    command.wait_for("Tunnel URL: serveousercontent.com:34567")
    command.wait_for("Tunnel is running!")
    command.end(signal.SIGTERM)
    if sys.platform == "win32":
        os.kill(programs.calls()[0]["pid"], signal.SIGTERM)


@pytest.mark.parametrize("name", ["bore", "microsoft"])
def test_legacy_tunnel(programs, running, tmp_path, name):
    (tmp_path / "programs.log.login").touch()
    programs.install("bore", BORE)
    programs.install("devtunnel", DEVTUNNEL)
    command = running(*LEGACY, "--tunnel", name)
    command.wait_for("Tunnel is running!")
    assert {"bore": "bore.pub:20010", "microsoft": "https://abc123-8080.euw.devtunnels.ms"}[name] in command.output
    command.end(signal.SIGTERM)
    if sys.platform == "win32":
        os.kill(programs.calls()[-1]["pid"], signal.SIGTERM)


def test_foreground_json(programs, running, web_server):
    programs.install("cloudflared", CLOUDFLARED)
    result = flare("start", web_server, "-f", "--json", "--ttl", "1")
    assert result.returncode == 0
    assert json.loads(result.stdout) == {
        "status": "running", "url": CLOUDFLARED_URL, "port": web_server, "protocol": "http", "provider": "cloudflare",
        "warnings": []
    }
