import os
import signal
import subprocess
import sys
import threading
import time

import pytest

from conftest import is_running, wait_for
from flaredantic.core.process import ProcessRef, file_lock, spawn_detached

SLEEP = [sys.executable, "-c", "import time; time.sleep(3600)"]


def test_process_ref():
    process = subprocess.Popen(SLEEP)
    ref = ProcessRef.of(process.pid)
    assert ref.is_running() and not ref.wait(0.1)
    assert ref == ProcessRef.of(process.pid), "the start time never changes"
    assert ref.stop()
    assert not ref.is_running()  # Though nobody has asked for its exit code yet
    process.wait()
    assert ref.stop(), "it is gone already"


def test_process_ref_is_not_fooled_by_another_process_with_that_pid():
    process = subprocess.Popen(SLEEP)
    try:
        old = ProcessRef(process.pid, "earlier")
        assert not old.is_running()
        assert old.stop()
        assert process.poll() is None
    finally:
        process.kill()
        process.wait()


@pytest.mark.skipif(sys.platform == "win32", reason="there is no way to ask on Windows")
def test_process_ref_kills_what_does_not_want_to_stop():
    process = subprocess.Popen(
        [sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print(flush=True); time.sleep(3600)"],
        stdout=subprocess.PIPE
    )
    process.stdout.readline()
    assert ProcessRef.of(process.pid).stop(timeout=0.3)
    assert process.wait() == -signal.SIGKILL
    process.stdout.close()


def test_no_such_process():
    process = subprocess.Popen([sys.executable, "-c", ""])
    process.wait()
    ref = ProcessRef.of(process.pid)
    assert ref.started is None
    assert not ref.is_running() and ref.stop()


def test_detached_process(tmp_path):
    # Whoever runs a program that has started one gets its output at once, and the
    # detached process goes on
    code = f"""
import os, sys
from pathlib import Path
sys.path.insert(0, {os.getcwd()!r})
from flaredantic.core.process import spawn_detached
with open("log", "wb") as log:
    process = spawn_detached({SLEEP!r}, log, Path("."), dict(os.environ))
print(process.pid)
process.returncode = 0
"""
    started = time.monotonic()
    result = subprocess.run(
        [sys.executable, "-c", code], stdout=subprocess.PIPE, encoding="utf-8", cwd=str(tmp_path), timeout=30
    )
    assert time.monotonic() - started < 20
    ref = ProcessRef.of(int(result.stdout))
    assert ref.is_running()
    if hasattr(os, "getsid"):
        assert os.getsid(ref.pid) == ref.pid, "it would get the signals of the terminal"
    assert ref.stop()


def test_detached_process_gets_input(tmp_path):
    with open(tmp_path / "log", "wb") as log:
        process = spawn_detached(
            [sys.executable, "-c", "print(input()[::-1])"], log, tmp_path, dict(os.environ)
        )
    process.stdin.write(b"olleh\n")
    process.stdin.close()
    process.wait(10)
    assert (tmp_path / "log").read_text().strip() == "hello"


def test_file_lock(tmp_path):
    order = []

    def other():
        with file_lock(tmp_path / "lock"):
            order.append("other")

    with file_lock(tmp_path / "lock"):
        thread = threading.Thread(target=other)
        thread.start()
        time.sleep(0.3)
        order.append("first")
    thread.join()
    assert order == ["first", "other"]


def test_file_lock_is_released_with_the_process(tmp_path):
    process = subprocess.Popen(
        [sys.executable, "-c", f"""
import sys, time
from pathlib import Path
sys.path.insert(0, {os.getcwd()!r})
from flaredantic.core.process import file_lock
with file_lock(Path("lock")):
    print("locked", flush=True); time.sleep(3600)
"""], stdout=subprocess.PIPE, cwd=str(tmp_path)
    )
    assert process.stdout.readline().strip() == b"locked"
    process.kill()
    process.wait()
    process.stdout.close()
    assert wait_for(lambda: not is_running(process.pid))
    with file_lock(tmp_path / "lock"):
        pass
