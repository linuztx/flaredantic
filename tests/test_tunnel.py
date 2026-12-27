"""
What all tunnels have in common, with a provider whose program is a few lines of Python
"""
import asyncio
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass

import pytest

from conftest import is_running, wait_for
from flaredantic import ConfigError, TunnelError
from flaredantic.base import BaseConfig, BaseTunnel

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="there are no such signals on Windows")

PROGRAM = """
import signal, sys, time
def say(line): print(line, flush=True)
"""
RUNNING = "say('URL https://one.example'); time.sleep(3600)"


@dataclass
class ExampleConfig(BaseConfig):
    protocol: str = "http"
    code: str = RUNNING


class ExampleTunnel(BaseTunnel):
    name = "example"
    label = "Example tunnel"
    program = "example"
    protocols = ("http", "tcp")
    config_class = ExampleConfig
    launched = 0

    def _launch(self):
        self.launched += 1
        return self._spawn([sys.executable, "-c", PROGRAM + self.config.code])

    def _parse_line(self, line):
        return line[4:] if line.startswith("URL ") else None


def example(code=RUNNING, **options):
    return ExampleTunnel(dict(options, port=8080, code=code))


def test_start_and_stop(events):
    tunnel = example()
    assert tunnel.start() == tunnel.tunnel_url == "https://one.example"
    pid = tunnel.tunnel_process.pid
    assert [process.pid for process in tunnel.processes] == [pid]
    assert not tunnel.wait(timeout=0.1)
    tunnel.stop()
    assert not is_running(pid)
    assert (tunnel.tunnel_url, tunnel.tunnel_process, tunnel.processes, tunnel.failure) == (None, None, [], None)
    assert tunnel.wait(timeout=0)
    assert events == [
        ("creating_tunnel", "Starting Example tunnel on port 8080..."),
        ("tunnel_url", "https://one.example"),
        ("tunnel_stopped", "Example tunnel stopped"),
    ]


def test_start_while_running_returns_the_url():
    with example() as tunnel:
        assert tunnel.start() == "https://one.example"
        assert tunnel.launched == 1


def test_can_be_started_again():
    tunnel = example()
    for _ in range(2):
        assert tunnel.start() == "https://one.example"
        tunnel.stop()


def test_stop_without_start(events):
    tunnel = example()
    tunnel.stop()
    tunnel.stop()
    assert events == []


def test_program_that_exits(events):
    tunnel = example("say('no'); say('such luck'); sys.exit(3)", timeout=30)
    started = time.monotonic()
    with pytest.raises(TunnelError, match="^example exited with code 3: no such luck$") as error:
        tunnel.start()
    assert time.monotonic() - started < 10, "waited for the timeout"
    assert error.value.code == "tunnel_failed"
    assert [event for event, _ in events].count("error") == 1


def test_timeout():
    tunnel = example("say('still trying'); time.sleep(3600)", timeout=1)
    with pytest.raises(TunnelError, match=r"^Timeout waiting for tunnel URL \(1s\): still trying$") as error:
        tunnel.start()
    assert error.value.code == "timeout"
    assert tunnel.processes == []


def test_program_that_can_not_be_run():
    tunnel = example()
    tunnel._launch = lambda: tunnel._spawn([os.path.join("no", "such", "program")])
    with pytest.raises(TunnelError, match="^Failed to start Example tunnel: "):
        tunnel.start()


def test_end_by_itself(events):
    with example("say('URL https://one.example'); time.sleep(0.5); say('connection lost'); sys.exit(1)") as tunnel:
        assert tunnel.wait(timeout=10)
        assert tunnel.tunnel_url is None
        assert tunnel.failure == "Example tunnel stopped unexpectedly: example exited with code 1: connection lost"
    assert events[-2:] == [("tunnel_stopped", "Example tunnel stopped"), ("error", tunnel.failure)]


def test_output_is_read_to_the_end(tmp_path):
    # A pipe takes 64 KiB. If nobody reads it, the program hangs, and the tunnel with it.
    done = tmp_path / "done"
    with example(f"""
say('URL https://one.example')
for _ in range(10000): say('x' * 100)
open({str(done)!r}, 'w').close(); time.sleep(3600)
"""):
        assert wait_for(done.exists), "the program hangs"


def test_stop_while_starting():
    tunnel = example("time.sleep(3600)", timeout=30)
    threading.Timer(0.5, tunnel.stop).start()
    started = time.monotonic()
    with pytest.raises(TunnelError) as error:
        tunnel.start()
    assert error.value.code == "stopped"
    assert time.monotonic() - started < 5


@posix_only
def test_program_that_does_not_want_to_stop(monkeypatch):
    monkeypatch.setattr("flaredantic.core.process.TERMINATE_TIMEOUT", 0.5)
    tunnel = example("signal.signal(signal.SIGTERM, signal.SIG_IGN); say('URL https://one.example'); time.sleep(3600)")
    tunnel.start()
    pid = tunnel.tunnel_process.pid
    tunnel.stop()
    assert not is_running(pid)


@posix_only
def test_ctrl_c_while_starting():
    tunnel = example("time.sleep(3600)", timeout=30)
    threading.Timer(0.5, signal.pthread_kill, (threading.main_thread().ident, signal.SIGINT)).start()
    with pytest.raises(KeyboardInterrupt):
        tunnel.start()
    assert tunnel.processes == []


@posix_only
def test_ctrl_c_while_stopping_leaves_nothing_behind():
    stubborn = "signal.signal(signal.SIGTERM, signal.SIG_IGN); say('URL https://one.example'); time.sleep(3600)"
    tunnel = example(stubborn)
    tunnel._prepare = lambda: tunnel._spawn([sys.executable, "-c", "import time; time.sleep(3600)"])
    tunnel.start()
    pids = [process.pid for process in tunnel.processes]
    assert len(pids) == 2
    threading.Timer(0.5, signal.pthread_kill, (threading.main_thread().ident, signal.SIGINT)).start()
    with pytest.raises(KeyboardInterrupt):
        tunnel.stop()
    assert not any(map(is_running, pids))


def test_new_url_while_running(events):
    tunnel = example("say('URL https://one.example'); time.sleep(0.3); say('URL https://two.example'); time.sleep(3600)")
    tunnel.url_changes = True
    with tunnel:
        assert wait_for(lambda: tunnel.tunnel_url == "https://two.example")
        assert wait_for(lambda: ("tunnel_url", "https://two.example") in events)
        assert "new URL" in tunnel.warnings[0]


def test_with_statement_stops_after_an_error():
    with pytest.raises(ZeroDivisionError):
        with example() as tunnel:
            pid = tunnel.tunnel_process.pid
            1 / 0
    assert not is_running(pid)


def test_async_with_statement():
    async def main():
        async with example() as tunnel:
            assert tunnel.tunnel_url == "https://one.example"
            return tunnel.tunnel_process.pid

    assert not is_running(asyncio.run(main()))


def test_cancelling_an_async_start():
    tunnel = example("time.sleep(3600)", timeout=30)

    async def main():
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(tunnel.__aenter__(), timeout=0.5)

    started = time.monotonic()
    asyncio.run(main())
    assert time.monotonic() - started < 5
    assert tunnel.processes == []


def test_on_change():
    states = []
    tunnel = example()
    tunnel.on_change = lambda: states.append((tunnel.tunnel_url, len(tunnel.processes)))
    with tunnel:
        pass
    assert states == [(None, 1), ("https://one.example", 1), (None, 0)]


def test_program_output_that_can_not_be_understood(caplog):
    tunnel = example("say('URL https://one.example'); time.sleep(3600)")
    parse, lines = tunnel._parse_line, iter(["error"])

    def parse_line(line):
        if next(lines, None):
            raise IndexError(line)
        return parse(line)

    tunnel._parse_line = parse_line
    tunnel.config.code = "say('?'); " + tunnel.config.code
    with tunnel:
        assert tunnel.tunnel_url == "https://one.example"


def test_debug_output(capfd):
    with example("say('URL https://one.example'); time.sleep(3600)"):
        pass
    assert "URL https://one.example" not in capfd.readouterr().err
    handler = logging.getLogger("flaredantic").handlers[0]
    handler.setStream(sys.stderr)  # As pytest has replaced it since
    with example("say('URL https://one.example'); time.sleep(3600)", verbose=True):
        pass
    assert "[DEBUG] URL https://one.example" in capfd.readouterr().err


def test_secrets_are_not_logged(caplog):
    caplog.set_level(logging.DEBUG, "flaredantic")
    tunnel = example(verbose=True)
    logging.getLogger("flaredantic").addHandler(caplog.handler)
    try:
        tunnel._spawn([sys.executable, "-c", "", "hunter2+tcp@example"], secrets=["hunter2", None])
    finally:
        logging.getLogger("flaredantic").removeHandler(caplog.handler)
        tunnel.stop()
    assert "***+tcp@example" in caplog.text
    assert "hunter2" not in caplog.text


def test_unsupported_protocol():
    with pytest.raises(ConfigError, match=r"^example doesn't support tls \(it supports http, tcp\)$") as error:
        example(protocol="tls")
    assert error.value.code == "unsupported_protocol"


def run_script(code, **env):
    source = f"import sys; sys.path[:0] = {[os.path.dirname(__file__), os.getcwd()]!r}\n{code}"
    return subprocess.run(
        [sys.executable, "-c", source], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
        env=dict(os.environ, **env), timeout=30
    )


def test_exit_without_stop():
    result = run_script("""
from test_tunnel import example
tunnel = example(); tunnel.start(); print("PID", tunnel.tunnel_process.pid)
""")
    assert result.returncode == 0, result.stdout
    pid = int(result.stdout.split("PID ")[1].split()[0])
    assert not is_running(pid)


@pytest.mark.skipif(not hasattr(os, "fork"), reason="there is no fork() on Windows")
def test_exit_of_a_forked_child_does_not_stop_the_tunnel():
    result = run_script("""
import os, warnings
warnings.simplefilter("ignore")
from test_tunnel import example
tunnel = example(); tunnel.start()
pid = os.fork()
if pid == 0: sys.exit(0)
os.waitpid(pid, 0)
print("STILL RUNNING" if tunnel.processes else "GONE")
""")
    assert "STILL RUNNING" in result.stdout, result.stdout
