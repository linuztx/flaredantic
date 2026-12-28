from dataclasses import dataclass, field
from typing import Optional
from ...base.config import BaseConfig


@dataclass
class BoreConfig(BaseConfig):
    """Configuration for bore tunnel"""
    protocol: str = "tcp"  # tcp only
    server: str = "bore.pub"  # Or a bore server of your own
    remote_port: int = 0  # Public port, 0 lets the server pick one
    secret: Optional[str] = field(default=None, repr=False)  # If the server needs one
