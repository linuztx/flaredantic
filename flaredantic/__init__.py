from .tunnel.cloudflare import FlareTunnel, FlareConfig
from .tunnel.serveo import ServeoTunnel, ServeoConfig
from .tunnel.microsoft import MicrosoftTunnel, MicrosoftConfig
from .tunnel.tailscale import TailscaleTunnel, TailscaleConfig
from .tunnel.localhost_run import LocalhostRunTunnel, LocalhostRunConfig
from .tunnel.pinggy import PinggyTunnel, PinggyConfig
from .tunnel.bore import BoreTunnel, BoreConfig
from .core.exceptions import (
    FlaredanticError,
    ConfigError,
    TunnelError,
    ActionRequiredError,
    DownloadError,
    SSHError,
    CloudflaredError,
    ServeoError,
    MicrosoftError,
    MicrosoftDownloadError,
    MicrosoftTunnelError,
    TailscaleError,
    TailscaleDownloadError,
    TailscaleTunnelError
)
from .core.notify import (
    NotifyEvent,
    NotifyData,
    NotifyCallback,
    Notifier,
    notifier
)
from .providers import TunnelProvider
from .tunnel_manager import TunnelManager, tunnel_manager
from .__version__ import __version__

# For backward compatibility
TunnelConfig = FlareConfig

__all__ = [
    # Cloudflare provider
    "FlareTunnel",
    "FlareConfig",
    "TunnelConfig",

    # Serveo provider
    "ServeoTunnel",
    "ServeoConfig",

    # Microsoft provider
    "MicrosoftTunnel",
    "MicrosoftConfig",

    # Tailscale provider
    "TailscaleTunnel",
    "TailscaleConfig",

    # localhost.run provider
    "LocalhostRunTunnel",
    "LocalhostRunConfig",

    # Pinggy provider
    "PinggyTunnel",
    "PinggyConfig",

    # bore provider
    "BoreTunnel",
    "BoreConfig",

    # Tunnel Manager
    "TunnelManager",
    "TunnelProvider",
    "tunnel_manager",

    # Notification system
    "NotifyEvent",
    "NotifyData",
    "NotifyCallback",
    "Notifier",
    "notifier",

    # Exceptions
    "FlaredanticError",
    "ConfigError",
    "TunnelError",
    "ActionRequiredError",
    "DownloadError",
    "SSHError",
    "CloudflaredError",
    "ServeoError",
    "MicrosoftError",
    "MicrosoftDownloadError",
    "MicrosoftTunnelError",
    "TailscaleError",
    "TailscaleDownloadError",
    "TailscaleTunnelError",

    # Version
    "__version__",
]
