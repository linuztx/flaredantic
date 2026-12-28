from dataclasses import dataclass, field
from typing import Optional
from ...base.ssh import SSHConfig


@dataclass
class PinggyConfig(SSHConfig):
    """Configuration for Pinggy tunnel"""
    protocol: str = "http"  # http, https, tcp or tls
    token: Optional[str] = field(default=None, repr=False)  # Of a Pinggy Pro account
