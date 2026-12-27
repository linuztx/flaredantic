from typing import Any, Dict, Optional, Union
import threading

from .base.config import BaseConfig
from .base.tunnel import BaseTunnel
from .core.notify import notifier, NotifyCallback
from .providers import TunnelProvider, get_provider


class TunnelManager:
    """
    Singleton manager for tunnel operations.
    Provides a unified interface for creating and managing tunnels
    with notification support for frontend integration.
    """
    _instance: Optional["TunnelManager"] = None
    _lock = threading.Lock()
    _tunnel: Optional[BaseTunnel]
    _provider: Optional[TunnelProvider]

    def __new__(cls) -> "TunnelManager":
        with cls._lock:
            if cls._instance is None:
                instance = super().__new__(cls)
                instance._tunnel = None
                instance._provider = None
                cls._instance = instance
        return cls._instance

    @property
    def tunnel(self) -> Optional[BaseTunnel]:
        """Get the current tunnel instance"""
        return self._tunnel

    @property
    def tunnel_url(self) -> Optional[str]:
        """Get the current tunnel URL"""
        tunnel = self._tunnel
        return tunnel.tunnel_url if tunnel else None

    @property
    def provider(self) -> Optional[TunnelProvider]:
        """Get the current provider"""
        return self._provider

    @property
    def is_running(self) -> bool:
        """Check if a tunnel is currently running"""
        return self.tunnel_url is not None

    def subscribe(self, callback: NotifyCallback) -> None:
        """Subscribe to tunnel notifications"""
        notifier.subscribe(callback)

    def unsubscribe(self, callback: NotifyCallback) -> None:
        """Unsubscribe from tunnel notifications"""
        notifier.unsubscribe(callback)

    def create_tunnel(
        self,
        provider: Union[TunnelProvider, str],
        config: Union[BaseConfig, Dict[str, Any]]
    ) -> str:
        """
        Create and start a tunnel, after stopping the current one if there is one.

        Args:
            provider: The tunnel provider to use, see TunnelProvider
            config: Configuration for the tunnel (provider-specific config or dict)

        Returns:
            The tunnel URL

        Raises:
            ValueError: If the provider or an option is not supported
            TunnelError: If tunnel creation fails
            DownloadError: If the provider's program can't be downloaded
        """
        self.stop()
        tunnel = get_provider(provider)(config)
        with self._lock:
            self._tunnel = tunnel
            self._provider = TunnelProvider(tunnel.name)
        try:
            return tunnel.start()  # stop() can interrupt this from another thread
        except BaseException:
            self._forget(tunnel)
            raise

    def stop(self) -> None:
        """Stop the current tunnel"""
        tunnel = self._tunnel
        if tunnel:
            self._forget(tunnel)
            tunnel.stop()

    def _forget(self, tunnel: BaseTunnel) -> None:
        with self._lock:
            if self._tunnel is tunnel:
                self._tunnel = None
                self._provider = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop()


# Global singleton instance
tunnel_manager = TunnelManager()
