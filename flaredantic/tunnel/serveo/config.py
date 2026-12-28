from dataclasses import dataclass
from ...base.ssh import SSHConfig


@dataclass
class ServeoConfig(SSHConfig):
    """Configuration for Serveo tunnel"""
    tcp: bool = False  # The same as protocol="tcp"
    protocol: str = "http"  # http or tcp

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.tcp:
            self.protocol = "tcp"
        self.tcp = self.protocol == "tcp"
