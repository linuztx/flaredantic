"""
Tunnels in the background, with the API and with several processes at once
"""
import json
import os
import signal
import subprocess
import sys
import threading
import time

import pytest

from conftest import is_running, wait_for
from fakes import (
    BORE, CLOUDFLARED, CLOUDFLARED_CONNECTED, CLOUDFLARED_URL, CLOUDFLARED_URL_LINES, DEVTUNNEL, TAILSCALE, TAILSCALED
)
from flaredantic import ActionRequiredError, ConfigError, TunnelError, background
from flaredantic.background import store, worker

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="there are no such signals on Windows")
linux_only = pytest.mark.skipif(sys.platform != "linux", reason="only on Linux there is a private Tailscale")


def python(code):
    """
    Run code in another process, which can be stopped any time
    """
    return subprocess.Popen(
        [sys.executable, "-c", f"from flaredantic import background\n{code}"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8"
    )


def names(tunnels):
    return [tunnel.name for tunnel in tunnels]


def test_start_and_stop(programs):
    programs.install("cloudflared", CLOUDFLARED)
    tunnel = background.start(8080)
    assert (tunnel.name, tunnel.status, tunnel.url) == ("cloudflare-8080", "running", CLOUDFLARED_URL)
    assert (tunnel.provider, tunnel.protocol, tunnel.port, tunnel.reused) == ("cloudflare", "http", 8080, False)
    assert tunnel.expires_at is None
    assert tunnel.worker.is_running() and all(child.is_running() for child in tunnel.children)
    assert background.list_tunnels() == [tunnel]
    background.stop(tunnel)
    assert not tunnel.worker.is_running() and not any(child.is_running() for child in tunnel.children)
    assert background.list_tunnels() == background.find("cloudflare-8080") == []
    background.stop(tunnel)  # Nothing to do any more


def test_goes_on_after_the_program_that_started_it(programs):
    programs.install("cloudflared", CLOUDFLARED)
    process = python("print(background.start(8080).url)")
    # This would wait for the tunnel to end if that kept the output open
    output, errors = process.communicate(timeout=30)
    assert output.strip() == CLOUDFLARED_URL, errors
    assert background.start(8080).reused
    assert len(programs.calls()) == 1


@pytest.mark.parametrize("arguments, reused", [
    (dict(), True),
    (dict(provider="cloudflare"), True),
    (dict(protocol="http"), True),
    (dict(name="cloudflare-8080"), True),
    (dict(ttl=60, timeout=20, verbose=True), True),
    (dict(port=9090), False),
    (dict(protocol="https"), False),
    (dict(name="other"), False),
    (dict(provider="bore"), False),
])
def test_reuse(programs, arguments, reused):
    programs.install("cloudflared", CLOUDFLARED)
    programs.install("bore", BORE)
    first = background.start(8080)
    second = background.start(**dict({"port": 8080}, **arguments))
    assert second.reused is reused
    assert (second.worker == first.worker) is reused
    assert len(background.list_tunnels()) == (1 if reused else 2)


def test_any_provider_will_do_unless_there_is_a_preference(programs):
    programs.install("cloudflared", CLOUDFLARED)
    programs.install("bore", BORE)
    tcp = background.start(8080, "bore")
    assert background.start(8080, protocol="tcp", name=None).worker == tcp.worker
    assert background.start(8080, protocol="http").provider == "cloudflare"


def test_reuse_with_options(programs):
    programs.install("bore", BORE)
    tunnel = background.start(5432, "bore", remote_port=4000, secret="s3cret")
    assert tunnel.url == "bore.pub:4000"
    assert tunnel.options == {"server": "bore.pub", "remote_port": 4000}, "without the secret"
    assert background.start(5432, "bore").reused
    assert background.start(5432, "bore", remote_port="4000").reused
    with pytest.raises(TunnelError, match="^bore-5432 is running already, with other options$") as error:
        background.start(5432, "bore", remote_port=5000)
    assert error.value.code == "name_in_use"
    assert background.start(5432, "bore", name="other", remote_port=5000).url == "bore.pub:5000"


def test_name_in_use(programs):
    programs.install("cloudflared", CLOUDFLARED)
    background.start(8080, name="app")
    with pytest.raises(TunnelError, match="^app is running already, with other options$"):
        background.start(9090, name="app")
    assert background.start(8080).name == "app"


@pytest.mark.parametrize("arguments", [
    dict(port=0), dict(port=1, provider="nope"), dict(port=1, protocol="udp"), dict(port=1, provider="bore", protocol="http"),
    dict(port=1, name="1"), dict(port=1, name="../x"), dict(port=1, name=".x"), dict(port=1, ttl=0), dict(port=1, nope=1)
])
def test_wrong_arguments(home, arguments):
    with pytest.raises(ConfigError):
        background.start(**arguments)
    assert not home.exists(), "nothing has been started"


def test_started_twice_at_once(programs):
    programs.install("cloudflared", CLOUDFLARED)
    processes = [python("print(background.start(8080).url)") for _ in range(4)]
    for process in processes:
        output, errors = process.communicate(timeout=60)
        assert output.strip() == CLOUDFLARED_URL, errors
    assert len(programs.calls()) == 1


def test_find(programs):
    programs.install("cloudflared", CLOUDFLARED)
    programs.install("bore", BORE)
    background.start(8080, name="app")
    background.start(5432, "bore")
    for target in ("app", 8080, "8080", CLOUDFLARED_URL, CLOUDFLARED_URL.upper() + "/some/page", CLOUDFLARED_URL[8:]):
        assert names(background.find(target)) == ["app"], target
    for target in ("bore-5432", 5432, "bore.pub:20010"):
        assert names(background.find(target)) == ["bore-5432"], target
    for target in ("other", 80, "https://bore.pub"):
        assert background.find(target) == [], target


def test_secrets_are_not_written_down(programs, home):
    programs.install("bore", BORE)
    tunnel = background.start(5432, "bore", server="secret.example", secret="s3cret", verbose=True)
    assert programs.calls()[0]["secret"] == "s3cret"
    for path in home.rglob("*"):
        if path.is_file() and path.name != programs.log.name and path.parent.name == "tunnels":
            assert "s3cret" not in path.read_text(encoding="utf-8", errors="replace"), path
    if sys.platform != "win32":
        assert (home / "tunnels").stat().st_mode & 0o077 == 0
        with open(f"/proc/{tunnel.worker.pid}/cmdline") if os.path.exists("/proc/self") else open(os.devnull) as file:
            assert "s3cret" not in file.read()


def test_time_to_live(programs):
    programs.install("cloudflared", CLOUDFLARED)
    tunnel = background.start(8080, ttl=1.5)
    assert tunnel.expires_at >= tunnel.started_at
    assert wait_for(lambda: not tunnel.worker.is_running())
    assert not any(child.is_running() for child in tunnel.children)
    ended = background.find(8080)[0]
    assert (ended.status, ended.url, ended.error) == ("expired", None, None)
    assert background.list_tunnels() == []
    assert not background.start(8080).reused


@pytest.mark.parametrize("ttl, expected", [(None, 3600), (60, 60), (3 * 3600, 3600)])
def test_time_limit_of_the_provider(programs, ttl, expected):
    programs.install("ssh-keygen", "", programs.path)
    programs.install("ssh", """
say("Your tunnel will expire in 60 minutes.", "https://ab-1-2.run.pinggy-free.link")
run_until_stopped()
""", programs.path)
    tunnel = background.start(8080, "pinggy", ttl=ttl)
    assert expected - 30 < store.seconds_until(tunnel.expires_at) <= expected


def test_failure(programs):
    programs.install("cloudflared", "say('no luck today')\nsys.exit(1)")
    with pytest.raises(TunnelError, match="^cloudflared exited with code 1: no luck today$"):
        background.start(8080)
    tunnel = background.find(8080)[0]
    assert (tunnel.status, tunnel.is_active) == ("failed", False)
    assert tunnel.error == {"code": "tunnel_failed", "message": "cloudflared exited with code 1: no luck today", "hint": None}
    assert any("no luck today" in line for line in background.read_log(tunnel))
    assert len(background.read_log(tunnel, lines=2)) == 2
    background.stop(tunnel)
    assert background.find(8080) == [] and background.read_log(tunnel) == []


def test_end_by_itself(programs):
    programs.install("cloudflared", f"""
{CLOUDFLARED_URL_LINES}
{CLOUDFLARED_CONNECTED}
time.sleep(1)
say("lost the connection")
sys.exit(1)
""")
    tunnel = background.start(8080)
    assert wait_for(lambda: not background.list_tunnels())
    ended = background.find(tunnel.name)[0]
    assert ended.status == "failed" and ended.url is None
    assert ended.error["code"] == "closed"
    assert ended.error["message"].endswith("cloudflared exited with code 1: lost the connection")


def test_killed_worker(programs):
    programs.install("cloudflared", CLOUDFLARED)
    tunnel = background.start(8080)
    os.kill(tunnel.worker.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    assert wait_for(lambda: not tunnel.worker.is_running())
    assert background.list_tunnels() == []
    assert not any(child.is_running() for child in tunnel.children), "the port is still public"
    assert background.find(8080)[0].error["code"] == "killed"
    assert not background.start(8080).reused


def test_worker_that_does_not_even_start(programs, monkeypatch):
    broken = programs.install("python", "say('No module named flaredantic')\nsys.exit(1)")
    monkeypatch.setattr(sys, "executable", str(broken))
    with pytest.raises(TunnelError) as error:
        background.start(8080)
    assert error.value.code == "killed"
    assert background.read_log(background.find(8080)[0]) == ["No module named flaredantic"]


@posix_only
def test_worker_stops_cleanly_when_asked_to(programs):
    programs.install("cloudflared", CLOUDFLARED)
    tunnel = background.start(8080)
    os.kill(tunnel.worker.pid, signal.SIGTERM)
    assert wait_for(lambda: not tunnel.worker.is_running())
    assert not any(child.is_running() for child in tunnel.children)
    assert background.find(8080) == []


@pytest.mark.parametrize("killed", [False, True])
def test_stop_while_starting(programs, monkeypatch, killed):
    programs.install("cloudflared", "run_until_stopped()")
    if killed:  # As always on Windows. It is stop() that cleans up then, a moment later.
        monkeypatch.setattr(signal, "SIGTERM", getattr(signal, "SIGKILL", signal.SIGTERM))
        delete = store.delete
        monkeypatch.setattr(store, "delete", lambda name: (time.sleep(0.5), delete(name)))
    errors = []

    def start():
        try:
            background.start(8080)
        except TunnelError as e:
            errors.append(e.code)

    thread = threading.Thread(target=start)
    thread.start()
    assert wait_for(programs.calls)
    background.stop(background.find(8080)[0])
    thread.join(10)
    assert errors == ["stopped"]


@posix_only
@pytest.mark.parametrize("running_before", [False, True])
def test_ctrl_c_while_starting(programs, running_before):
    programs.install("cloudflared", "run_until_stopped()")
    code = "try: background.start(8080)\nexcept KeyboardInterrupt: print('interrupted')"
    processes = [python(code) for _ in range(2 if running_before else 1)]
    assert wait_for(programs.calls)
    time.sleep(0.5)
    # Whoever has launched the tunnel stops it, the other one only stops waiting
    launcher, *others = sorted(
        processes, key=lambda process: process.pid != parent_of(background.find(8080)[0].worker.pid)
    )
    for process in others or [launcher]:
        process.send_signal(signal.SIGINT)
        assert process.communicate(timeout=20)[0].strip() == "interrupted"
    assert len(background.list_tunnels()) == (1 if running_before else 0)
    for process in processes:
        process.kill()
        process.communicate()


def parent_of(pid):
    return int(subprocess.check_output(["ps", "-o", "ppid=", "-p", str(pid)]))


def test_action_required(programs, tmp_path):
    programs.install("devtunnel", DEVTUNNEL)
    with pytest.raises(ActionRequiredError, match="^Login required: https://github.com/login/device - Code: ABCD-1234$") as error:
        background.start(8080, "microsoft")
    assert error.value.action["url"] == "https://github.com/login/device"
    assert error.value.action["code"] == "ABCD-1234"
    assert not error.value.repeated
    tunnel = background.find(8080)[0]
    assert (tunnel.status, tunnel.action, tunnel.message) == ("action_required", error.value.action, "")

    # Asking again too early: it waits a while before it says the same thing again
    started = time.monotonic()
    with pytest.raises(ActionRequiredError) as error:
        background.start(8080, "microsoft", timeout=1)
    assert time.monotonic() - started >= 1
    assert error.value.repeated

    # The user logs in while someone is asking for the tunnel
    threading.Timer(0.5, (tmp_path / "programs.log.login").touch).start()
    tunnel = background.start(8080, "microsoft")
    assert tunnel.url == "https://abc123-8080.euw.devtunnels.ms"
    assert tunnel.action is None and tunnel.reused
    assert len(programs.calls("devtunnel")) == 8, "there was one worker all along"


@linux_only
def test_every_link_is_returned_at_once(programs, home, tmp_path):
    programs.install("tailscale", TAILSCALE, home / "tailscale")
    programs.install("tailscaled", TAILSCALED, home / "tailscale")
    (tmp_path / "programs.log.cert").touch()
    for _ in range(2):  # The second time, the link to enable Funnel is the same. Nobody has seen it from this tunnel.
        (tmp_path / "programs.log.login").unlink(missing_ok=True)
        with pytest.raises(ActionRequiredError) as error:
            background.start(8080, "tailscale")
        assert error.value.action["type"] == "login"

        # The user logs in, and tells that later. Meanwhile the next step has come up.
        (tmp_path / "programs.log.login").touch()
        assert wait_for(lambda: (background.find(8080)[0].action or {}).get("type") == "enable_funnel")
        started = time.monotonic()
        with pytest.raises(ActionRequiredError) as error:
            background.start(8080, "tailscale")
        assert error.value.action["url"] == "https://login.tailscale.com/f/funnel?node=abc"
        assert not error.value.repeated and time.monotonic() - started < 1
        background.stop(background.find(8080)[0])
        assert [path.name for path in store.directory().iterdir()] == [".lock"]


def test_wait_for_user(programs, tmp_path):
    programs.install("devtunnel", DEVTUNNEL)
    states = []

    def on_progress(tunnel):
        states.append(tunnel.status)
        if tunnel.action:
            (tmp_path / "programs.log.login").touch()

    assert background.start(8080, "microsoft", wait_for_user=True, on_progress=on_progress).url
    assert states[0] == "starting" and states[-1] == "running" and "action_required" in states


def test_progress(programs):
    programs.install("cloudflared", CLOUDFLARED)
    messages = []
    background.start(8080, on_progress=lambda tunnel: messages.append(tunnel.message))
    assert "Starting Cloudflare tunnel on port 8080..." in messages


def test_unreadable_files_are_ignored(programs):
    programs.install("cloudflared", CLOUDFLARED)
    store.directory().mkdir(parents=True)
    for name, content in (("broken", "{"), ("empty", ""), ("other-version", '{"id": 1}'), ("list", "[]")):
        (store.directory() / f"{name}.json").write_text(content)
    assert background.list_tunnels() == []
    background.start(8080, name="broken")
    assert names(background.list_tunnels()) == ["broken"]


def test_ended_tunnels_are_forgotten_eventually(programs):
    programs.install("cloudflared", CLOUDFLARED)
    store.directory().mkdir(parents=True)
    for name, age in (("new", 0), ("old", background.REMEMBER + 60)):
        store.save(store.BackgroundTunnel(name, "cloudflare", "http", 80, status="failed"))
        changed = time.time() - age
        os.utime(store.directory() / f"{name}.json", (changed, changed))
    background.start(8080)
    assert background.find("new") and not background.find("old")


# -- In this process --------------------------------------------------------------------

@pytest.fixture
def run_worker(monkeypatch):
    """
    Runs a worker in a thread, as if it were a process of its own
    """
    threads = []

    store.directory().mkdir(parents=True)

    def run(name, config):
        record = store.BackgroundTunnel(name, "cloudflare", "http", 8080, worker=store.ProcessRef.of(os.getpid()))
        store.save(record)
        runner = worker.Worker(record)
        threads.append((runner, threading.Thread(target=runner.run, args=(dict(config, port=8080),))))
        threads[-1][1].start()
        return runner

    yield run
    for runner, thread in threads:
        if runner.tunnel:
            runner.tunnel.stop()
        thread.join(10)


def test_nobody_opens_the_link(programs, monkeypatch, run_worker):
    monkeypatch.setattr(worker, "ACTION_TIMEOUT", 0.5)
    programs.install("cloudflared", CLOUDFLARED)
    monkeypatch.setattr(
        "flaredantic.FlareTunnel._prepare",
        lambda tunnel: (tunnel._ask_user("login", "Login required", "https://login.example"), tunnel._stop_event.wait(10))
    )
    run_worker("app", {})
    assert wait_for(lambda: store.load("app").status == "failed")
    assert store.load("app").error["code"] == "action_timeout"


def test_every_link_gets_its_time(programs, monkeypatch, run_worker):
    monkeypatch.setattr(worker, "ACTION_TIMEOUT", 1)

    def ask(tunnel):
        tunnel.binary_path = programs.install("cloudflared", CLOUDFLARED)
        for step in range(4):  # Each of them is done in time
            tunnel._ask_user("login", "Login required", f"https://login.example/{step}")
            time.sleep(0.5)
        tunnel._user_is_done()

    monkeypatch.setattr("flaredantic.FlareTunnel._prepare", ask)
    run_worker("app", {})
    assert wait_for(lambda: store.load("app").status in ("running", "failed"))
    assert store.load("app").error is None


def test_unexpected_error(monkeypatch, run_worker):
    monkeypatch.setattr("flaredantic.FlareTunnel.__init__", lambda tunnel, config: 1 / 0)
    run_worker("app", {})
    assert wait_for(lambda: store.load("app").status == "failed")
    assert store.load("app").error == {"code": "error", "message": "division by zero", "hint": None}


def test_download_progress(programs, monkeypatch, run_worker, tmp_path):
    messages = []
    save = store.save
    monkeypatch.setattr(store, "save", lambda tunnel: (messages.append(tunnel.message), save(tunnel)))
    downloaded = tmp_path / "downloaded"

    def download(tunnel):
        from flaredantic import NotifyEvent
        tunnel.notify(NotifyEvent.DOWNLOADING, "Downloading cloudflared...")
        tunnel.notify(NotifyEvent.DOWNLOAD_PROGRESS, "Downloading: 12.3%", {"percent": 12.3})
        tunnel.binary_path = programs.install("cloudflared", CLOUDFLARED)
        downloaded.touch()

    monkeypatch.setattr("flaredantic.FlareTunnel._prepare", download)
    run_worker("app", {})
    assert wait_for(lambda: store.load("app").status == "running")
    assert messages[1:3] == ["Downloading cloudflared...", "Downloading cloudflared... 12%"]
    assert store.load("app").message == ""


def test_log_is_cut(programs, tmp_path):
    done = tmp_path / "done"
    programs.install("cloudflared", f"""
{CLOUDFLARED_URL_LINES}
{CLOUDFLARED_CONNECTED}
for number in range(20000):
    say(f"ERR {{number}} " + "x" * 100)
open({str(done)!r}, "w").close()
run_until_stopped()
""")
    tunnel = background.start(8080)
    assert wait_for(done.exists, 60)
    path = store.log_path(tunnel.name)
    assert wait_for(lambda: " ERR 19999 " in path.read_text())
    assert path.stat().st_size <= worker.MAX_LOG_SIZE + 1000
    lines = path.read_text().splitlines()
    assert len(lines) > 1000
    assert all("] ERR " in line for line in lines), "a line is broken"


def test_state_is_json(programs):
    programs.install("cloudflared", CLOUDFLARED)
    tunnel = background.start(8080, ttl=60)
    data = json.loads((store.directory() / "cloudflare-8080.json").read_text())
    assert data["url"] == CLOUDFLARED_URL
    assert data["expires_at"] == tunnel.expires_at
    assert is_running(data["worker"][0])
