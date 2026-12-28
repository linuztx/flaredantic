from dataclasses import dataclass
from ...base.ssh import SSHConfig


@dataclass
class LocalhostRunConfig(SSHConfig):
    """Configuration for localhost.run tunnel"""
    protocol: str = "http"  # http only
