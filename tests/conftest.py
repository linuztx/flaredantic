import json
import os
import runpy
import signal
import socket
import sys
import textwrap
import time
from pathlib import Path
from typing import Optional

import pytest

import flaredantic
from flaredantic import background, notifier
from flaredantic.core.process import ProcessRef
from servers import NameServer

# Runs at the start of every Python process of a test
OFFLINE = '''\
import socket
real_getaddrinfo = socket.getaddrinfo

def getaddrinfo(host, port, *args, **options):
    if host == "kevin.ns.cloudflare.com":
        return real_getaddrinfo("127.0.0.1", NAME_SERVER_PORT, *args, **options)
    if host in (None, "", "localhost", "127.0.0.1", "::1"):
        return real_getaddrinfo(host, port, *args, **options)
    raise socket.gaierror(socket.EAI_NONAME, f"The tests have no internet, {host} can't be reached")

socket.getaddrinfo = getaddrinfo
'''

# Runs before the code of every fake program. FAKE_LOG is a line for every call.
PRELUDE = '''\
import json, os, signal, sys, time
args = sys.argv[1:]

def say(*lines):
    for line in lines:
        print(line, flush=True)

def run_until_stopped():
    while True:
        time.sleep(3600)

with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps({"program": PROGRAM, "args": args, "pid": os.getpid(), "secret": os.environ.get("BORE_SECRET")}) + "\\n")
'''


class Programs:
    """
    Fake tunnel programs: executables that run Python code and print what the real ones print
    """
    def __init__(self, home: Path, path: Path, log: Path) -> None:
        self.home = home
        self.path = path
        self.log = log

    def install(self, name: str, code: str, directory: Optional[Path] = None) -> Path:
        """
        Create a program

        Args:
            name: Its name
            code: What it does. The code can use args, say() and run_until_stopped().
            directory: Where to put it (default: where flaredantic puts its downloads).
                Those in self.path are found by name.
        """
        directory = directory or self.home
        source = f"PROGRAM = {name!r}\n{PRELUDE}\n{textwrap.dedent(code)}"
        directory.mkdir(parents=True, exist_ok=True)
        if sys.platform != "win32":
            path = directory / name
            path.write_text(f"#!{sys.executable}\n{source}")
            path.chmod(0o755)
            return path
        from distlib.scripts import ScriptMaker
        sources = directory / "sources"
        sources.mkdir(exist_ok=True)
        (sources / f"{name}.py").write_text(f"#!python\n{source}")
        maker = ScriptMaker(str(sources), str(directory))
        maker.executable = sys.executable
        maker.clobber = True
        maker.make(f"{name}.py")
        return directory / f"{name}.exe"

    def calls(self, name=None):
        """
        Get how the programs were called so far, as dicts with program, args, pid and secret
        """
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        return [call for call in map(json.loads, lines) if name in (None, call["program"])]


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """
    A directory for everything flaredantic keeps, instead of the real one
    """
    path = tmp_path / "home"
    monkeypatch.setenv("FLAREDANTIC_HOME", str(path))
    for name in ("TS_AUTHKEY", "PINGGY_TOKEN", "TERMUX_VERSION", "NO_COLOR", "FORCE_COLOR"):
        monkeypatch.delenv(name, raising=False)
    return path


@pytest.fixture(autouse=True)
def name_server(tmp_path, monkeypatch):
    """
    Keeps the tests and what they start away from the internet, except for the live tests.
    Only the names of Cloudflare's tunnels are there, at a name server of our own.
    """
    source = str(Path(flaredantic.__file__).parents[1])
    monkeypatch.setenv("PYTHONPATH", source)
    if "FLAREDANTIC_LIVE" in os.environ:
        yield
        return
    with NameServer() as server:
        directory = tmp_path / "offline"
        directory.mkdir()
        script = directory / "sitecustomize.py"
        script.write_text(OFFLINE.replace("NAME_SERVER_PORT", str(server.port)))
        monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(directory), source]))
        monkeypatch.syspath_prepend(directory)  # Which the background processes get
        monkeypatch.setattr(socket, "getaddrinfo", socket.getaddrinfo)  # To put it back
        runpy.run_path(str(script))
        for name in ("HTTPS_PROXY", "https_proxy"):
            monkeypatch.setenv(name, "http://")
        yield server


@pytest.fixture(autouse=True)
def programs(home, tmp_path, monkeypatch):
    """
    Installs fake programs where they are found. Whatever a test does, none of them may
    be running afterwards: that would be a port that is still public.
    """
    log = tmp_path / "programs.log"
    monkeypatch.setenv("FAKE_LOG", str(log))
    path = tmp_path / "path"
    monkeypatch.setenv("PATH", str(path), prepend=os.pathsep)
    programs = Programs(home, path, log)
    yield programs
    for tunnel in background.list_tunnels():
        background.stop(tunnel)
    left = [call for call in programs.calls() if not wait_for(lambda: not is_running(call["pid"]), 5)]
    for call in left:
        os.kill(call["pid"], signal.SIGTERM)
    assert not left, "still running after the test"


@pytest.fixture
def events():
    """
    Notifications sent during the test, as (event, message) pairs
    """
    received = []

    def callback(data):
        received.append((data.event.value, data.message))

    notifier.subscribe(callback)
    yield received
    notifier.unsubscribe(callback)


def is_running(pid):
    return ProcessRef.of(pid).is_running()


def wait_for(condition, timeout=10):
    """
    Wait until condition() is true, returns False if it still isn't after timeout seconds
    """
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.02)
    return True
