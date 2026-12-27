import socket
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar, List, Optional, Sequence, Type

from ..core.exceptions import SSHError
from ..core.process import IS_WINDOWS
from ..utils.ssh import is_ssh_installed
from .config import BaseConfig, flaredantic_home
from .tunnel import BaseTunnel


@dataclass
class SSHConfig(BaseConfig):
    """Base configuration for tunnels that use the SSH client"""
    ssh_dir: Path = field(default_factory=lambda: flaredantic_home() / "ssh")
    known_host_file: Optional[Path] = None  # Default: known_hosts in ssh_dir

    def __post_init__(self) -> None:
        super().__post_init__()
        self.ssh_dir = Path(self.ssh_dir).expanduser().absolute()
        self.known_host_file = Path(self.known_host_file or self.ssh_dir / "known_hosts").expanduser().absolute()


class SSHTunnel(BaseTunnel):
    """
    Base class for providers whose tunnels are SSH remote port forwardings: nothing to
    download, the SSH client is all it takes
    """
    program = "ssh"
    ssh_error_class: ClassVar[Type[SSHError]] = SSHError

    config: SSHConfig

    def _prepare(self) -> None:
        if not is_ssh_installed():
            raise self.ssh_error_class("SSH client is not installed. Install OpenSSH and try again.")
        self.config.ssh_dir.mkdir(parents=True, exist_ok=True)

    def _forward(
        self,
        destination: str,
        remote_port: int,
        port: int = 22,
        options: Sequence[str] = (),
        command: Sequence[str] = (),
        secrets: Sequence[Optional[str]] = ()
    ) -> subprocess.Popen:
        """
        Forward a port of an SSH server to the local port

        Args:
            destination: The server, or user@server
            remote_port: Port to forward, 0 to let the server pick one
            port: Port of the SSH server
            options: More options for ssh
            command: Command to run on the server
            secrets: Parts of all this to keep out of the log
        """
        known_hosts = self.config.known_host_file
        assert known_hosts is not None  # See SSHConfig
        cmd: List[str] = [
            "ssh",
            "-T",
            # Whatever the user's configuration says: a connection that is shared would stay
            # open after ssh is stopped, and the server has no business with their SSH agent
            "-S", "none",
            "-a",
            "-p", str(port),
            "-R", f"{remote_port}:{self._local_host()}:{self.config.port}",
            "-o", f'UserKnownHostsFile="{known_hosts.as_posix()}"',  # Without the quotes, a space ends the path
            "-o", "StrictHostKeyChecking=accept-new",
            "-o", "ConnectTimeout=10",
            "-o", "ServerAliveInterval=30",  # Keep the connection alive, and notice when it is gone
            "-o", "ExitOnForwardFailure=yes",  # Exit if port forwarding fails
            *options,
            destination,
            *command
        ]
        # The pipe stays open and silent. At the end of its input ssh would tell the server
        # that this side is done, and a terminal's input is not for ssh to read.
        return self._spawn(cmd, secrets=secrets, stdin=subprocess.PIPE)

    def _local_host(self) -> str:
        """
        Get the host at which ssh can reach the local server
        """
        if not IS_WINDOWS:
            return "localhost"
        # On Windows, ssh thinks it is connected to the first address of localhost even if
        # nothing is there. That is ::1, and most servers are only at the other one.
        try:
            socket.create_connection(("::1", self.config.port), timeout=0.5).close()
            return "[::1]"
        except OSError:
            return "127.0.0.1"

    def _explain(self, line: str) -> str:
        return "" if line.startswith("Warning: Permanently added") else line  # The server is new, no problem

    def _own_key(self) -> List[str]:
        """
        Get the ssh options to log in with a key that is only used for tunnels. Some servers
        take any key, but ask for a password if there is none.
        """
        key = self.config.ssh_dir / "id_ed25519"
        if not key.exists():
            result = subprocess.run(
                ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "flaredantic", "-f", str(key)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=30
            )
            if not key.exists():
                self.logger.warning(f"Could not create an SSH key: {result.stdout.decode(errors='replace').strip()}")
                return []
        return ["-i", str(key), "-o", "IdentitiesOnly=yes"]
