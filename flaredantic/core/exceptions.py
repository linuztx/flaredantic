"""
Exceptions raised by flaredantic.

Everything derives from FlaredanticError. TunnelError and DownloadError say what went
wrong with any provider, the provider classes (CloudflaredError, ServeoError, ...) say
where it went wrong. What Cloudflare, Serveo, Microsoft and Tailscale raise is both, so
either one can be caught.
"""
from typing import Any, Dict, Optional


class FlaredanticError(Exception):
    """
    Base exception for all flaredantic errors

    Attributes:
        code: Short name of the problem that programs can rely on, e.g. "timeout"
        hint: What to try next, if there is something to suggest
    """
    code: str = "error"

    def __init__(self, message: str = "", *, code: Optional[str] = None, hint: Optional[str] = None) -> None:
        super().__init__(message)
        if code:
            self.code = code
        self.hint = hint


class ConfigError(FlaredanticError, ValueError):
    """Raised for options that are wrong or that a provider doesn't support"""
    code = "invalid_config"


class TunnelError(FlaredanticError):
    """Raised when a tunnel can't be started"""
    code = "tunnel_failed"


class ActionRequiredError(TunnelError):
    """
    Raised when someone has to open a link before a background tunnel can start

    Attributes:
        action: What to do: type (e.g. "login"), title, message, url, and for some logins a code
        repeated: Whether it was raised for the same thing before, which isn't done yet
    """
    code = "action_required"

    def __init__(self, action: Dict[str, Any], *, repeated: bool = False, hint: Optional[str] = None) -> None:
        super().__init__(action["message"], hint=hint)
        self.action = action
        self.repeated = repeated


class DownloadError(FlaredanticError):
    """Raised when the program of a provider can't be downloaded"""
    code = "download_failed"


class SSHError(TunnelError):
    """Raised when the SSH client a provider needs is missing"""
    code = "ssh_not_installed"


class CloudflaredError(FlaredanticError):
    """Base exception for cloudflared-related errors"""


class CloudflaredTunnelError(CloudflaredError, TunnelError):
    """Raised when a Cloudflare tunnel can't be started"""


class CloudflaredDownloadError(CloudflaredError, DownloadError):
    """Raised when cloudflared can't be downloaded"""


class ServeoError(TunnelError):
    """Base exception for Serveo-related errors"""


class ServeoSSHError(ServeoError, SSHError):
    """Raised when the SSH client Serveo needs is missing"""


class MicrosoftError(FlaredanticError):
    """Base exception for Microsoft-related errors"""


class MicrosoftTunnelError(MicrosoftError, TunnelError):
    """Raised when a Microsoft Dev Tunnel can't be started"""


class MicrosoftDownloadError(MicrosoftError, DownloadError):
    """Raised when the Microsoft Dev Tunnels CLI can't be downloaded"""


class TailscaleError(FlaredanticError):
    """Base exception for Tailscale-related errors"""


class TailscaleTunnelError(TailscaleError, TunnelError):
    """Raised when Tailscale Funnel can't be started"""


class TailscaleDownloadError(TailscaleError, DownloadError):
    """Raised when the Tailscale binaries can't be downloaded"""
