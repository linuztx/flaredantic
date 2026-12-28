"""
Processes, on every platform: stopping them, recognizing them again, and starting
ones that outlive this one
"""
import os
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Dict, Iterable, Iterator, List, NamedTuple, Optional

IS_WINDOWS = sys.platform == "win32"

# Seconds a process gets to exit after being asked to, before it is killed
TERMINATE_TIMEOUT = 5


def terminate(processes: Iterable[subprocess.Popen], timeout: Optional[float] = None) -> None:
    """
    Stop child processes one after the other, killing those that don't exit in time

    Args:
        processes: The processes to stop, in this order
        timeout: Seconds to wait before killing one (default: TERMINATE_TIMEOUT)
    """
    processes = list(processes)
    try:
        for process in processes:
            process.terminate()
            try:
                process.wait(timeout=TERMINATE_TIMEOUT if timeout is None else timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    except BaseException:
        # Ctrl+C from someone who doesn't want to wait. Still, none may be left behind.
        for process in processes:
            process.kill()
            process.wait()
        raise


def start_time(pid: int) -> Optional[str]:
    """
    Get when a process started, in a form that is only good for comparing

    Returns:
        None if there is no such process, or it has exited and only its entry is left
    """
    if IS_WINDOWS:
        return _windows_start_time(pid)
    try:
        with open(f"/proc/{pid}/stat", "rb") as file:
            # The second field is the program's name, which can contain anything
            fields = file.read().rpartition(b")")[2].split()
        return None if fields[0] in (b"Z", b"X") else fields[19].decode()
    except (OSError, IndexError):
        if os.path.exists("/proc/self/stat"):
            return None
    # No /proc on macOS. Fixed locale and time zone, so the answer never changes.
    result = subprocess.run(
        ["ps", "-o", "stat=", "-o", "lstart=", "-p", str(pid)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
        errors="replace",
        env=dict(os.environ, LC_ALL="C", TZ="UTC")
    )
    state, _, started = result.stdout.strip().partition(" ")
    return None if state.startswith("Z") else started.strip() or None


def _windows_start_time(pid: int) -> Optional[str]:
    import ctypes
    from ctypes import wintypes

    query_limited_information = 0x1000
    still_active = 259

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

    handle = kernel32.OpenProcess(query_limited_information, False, pid)
    if not handle:
        return None
    try:
        exit_code = wintypes.DWORD()
        created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)) or exit_code.value != still_active:
            return None
        if not kernel32.GetProcessTimes(handle, *map(ctypes.byref, (created, exited, kernel, user))):
            return None
        return str((created.dwHighDateTime << 32) | created.dwLowDateTime)
    finally:
        kernel32.CloseHandle(handle)


class ProcessRef(NamedTuple):
    """
    A process to find again later, from any program. PIDs get reused, so the PID alone
    could be another process by then. Together with the start time it can't.
    """
    pid: int
    started: Optional[str]

    @classmethod
    def of(cls, pid: int) -> "ProcessRef":
        return cls(pid, start_time(pid))

    def is_running(self) -> bool:
        return self.started is not None and start_time(self.pid) == self.started

    def wait(self, timeout: float) -> bool:
        """
        Wait for the process to exit, returns False if it is still running after timeout seconds
        """
        deadline = time.monotonic() + timeout
        while self.is_running():
            if time.monotonic() > deadline:
                return False
            time.sleep(0.05)
        return True

    def stop(self, timeout: float = TERMINATE_TIMEOUT) -> bool:
        """
        Ask the process to exit, and kill it if it doesn't in time. On Windows, where
        there is no way to ask, it is killed right away.

        Returns:
            False if it is still running
        """
        # SIGKILL doesn't exist on Windows, where SIGTERM already kills
        for sig in (signal.SIGTERM, getattr(signal, "SIGKILL", signal.SIGTERM)):
            if not self.is_running():
                return True
            try:
                os.kill(self.pid, sig)
            except ProcessLookupError:
                return True
            except PermissionError:
                pass  # On Windows, also what an exiting process answers
            if self.wait(timeout):
                return True
        return False


def spawn_detached(cmd: List[str], output: IO, cwd: Path, env: Dict[str, str]) -> subprocess.Popen:
    """
    Start a process that keeps running when this one, its terminal or its session ends

    Args:
        cmd: Command to run
        output: File for its output. It must not inherit ours: whoever runs this
            program may wait until everything holding its output has exited.
        cwd: Directory to run it in
        env: Its environment
    """
    def popen(**options) -> subprocess.Popen:
        return subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=output, stderr=subprocess.STDOUT,
            cwd=str(cwd), env=env, **options
        )

    if not IS_WINDOWS:
        return popen(start_new_session=True)

    # An invisible console of its own, which the programs it starts share. With no
    # console at all, each of those would open a window.
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    try:
        # Tools that run commands put them in a job, and may end everything in it afterwards
        return popen(creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB)  # type: ignore[attr-defined]
    except PermissionError:
        return popen(creationflags=flags)  # The job doesn't let anything out


@contextmanager
def file_lock(path: Path) -> Iterator[None]:
    """
    Hold an exclusive lock on a file, after waiting for other processes to release it
    """
    with open(path, "a+b") as file:
        if IS_WINDOWS:
            import msvcrt
            while True:
                try:
                    file.seek(0)
                    msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined]
                    break
                except OSError:
                    time.sleep(0.05)
            try:
                yield
            finally:
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)  # type: ignore[attr-defined]
        else:
            import fcntl
            try:
                fcntl.flock(file, fcntl.LOCK_EX)
            except OSError:
                pass  # Some network filesystems have no locks, go on without
            yield  # Closing the file releases the lock
