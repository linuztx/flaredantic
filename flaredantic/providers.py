"""
The tunnel providers. To add one, subclass BaseTunnel (or SSHTunnel) in a package under
tunnel/, then list it here and in TunnelProvider.
"""
from enum import Enum
from typing import Dict, List, Optional, Type, Union

from .base.config import PROTOCOLS
from .base.tunnel import BaseTunnel
from .core.exceptions import ConfigError
from .tunnel import (
    BoreTunnel,
    FlareTunnel,
    LocalhostRunTunnel,
    MicrosoftTunnel,
    PinggyTunnel,
    ServeoTunnel,
    TailscaleTunnel
)


class TunnelProvider(Enum):
    """Supported tunnel providers"""
    CLOUDFLARE = "cloudflare"
    SERVEO = "serveo"
    MICROSOFT = "microsoft"
    TAILSCALE = "tailscale"
    LOCALHOST_RUN = "localhost.run"
    PINGGY = "pinggy"
    BORE = "bore"


# In order of preference: the first one that can carry a protocol is the default for it
PROVIDERS: Dict[str, Type[BaseTunnel]] = {
    tunnel.name: tunnel for tunnel in (
        FlareTunnel,
        BoreTunnel,
        PinggyTunnel,
        LocalhostRunTunnel,
        ServeoTunnel,
        MicrosoftTunnel,
        TailscaleTunnel
    )
}


def get_provider(provider: Union[TunnelProvider, str, None], protocol: Optional[str] = None) -> Type[BaseTunnel]:
    """
    Get the tunnel class of a provider, or if that is None, of the best one for a protocol

    Raises:
        ConfigError: If there is no such provider or protocol
    """
    if provider is None:
        return providers_for(protocol or "http")[0]
    name = provider.value if isinstance(provider, TunnelProvider) else provider
    if name not in PROVIDERS:
        raise ConfigError(f"Unknown provider: {name} (available: {', '.join(PROVIDERS)})")
    return PROVIDERS[name]


def providers_for(protocol: str) -> List[Type[BaseTunnel]]:
    """
    Get the tunnel classes of the providers that can carry a protocol, best first

    Raises:
        ConfigError: If there is no such protocol
    """
    if protocol not in PROTOCOLS:
        raise ConfigError(
            f"Unknown protocol: {protocol} (available: {', '.join(PROTOCOLS)})", code="unsupported_protocol"
        )
    return [tunnel for tunnel in PROVIDERS.values() if protocol in tunnel.protocols]
