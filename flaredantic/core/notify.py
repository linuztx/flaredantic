from dataclasses import dataclass
from enum import Enum
import threading
from typing import Any, Callable, List, Optional


class NotifyEvent(Enum):
    """Event types for tunnel notifications"""
    DOWNLOADING = "downloading"
    DOWNLOAD_PROGRESS = "download_progress"
    DOWNLOAD_COMPLETE = "download_complete"
    CREATING_TUNNEL = "creating_tunnel"
    TUNNEL_URL = "tunnel_url"
    TUNNEL_STOPPED = "tunnel_stopped"
    ERROR = "error"
    INFO = "info"


@dataclass
class NotifyData:
    """Data payload for notification events"""
    event: NotifyEvent
    message: str
    data: Optional[Any] = None


# Type alias for callback functions
NotifyCallback = Callable[[NotifyData], None]


class Notifier:
    """
    Manages notification callbacks for tunnel events.
    Thread-safe singleton pattern.
    """
    _instance: Optional["Notifier"] = None
    _lock = threading.Lock()
    _callbacks: List[NotifyCallback]

    def __new__(cls) -> "Notifier":
        with cls._lock:
            if cls._instance is None:
                instance = super().__new__(cls)
                instance._callbacks = []
                cls._instance = instance
        return cls._instance

    def subscribe(self, callback: NotifyCallback) -> None:
        """Subscribe a callback to receive notifications"""
        with self._lock:
            if callback not in self._callbacks:
                self._callbacks.append(callback)

    def unsubscribe(self, callback: NotifyCallback) -> None:
        """Unsubscribe a callback from notifications"""
        with self._lock:
            if callback in self._callbacks:
                self._callbacks.remove(callback)

    def notify(self, event: NotifyEvent, message: str, data: Optional[Any] = None) -> None:
        """Emit a notification to all subscribers"""
        notify_data = NotifyData(event=event, message=message, data=data)
        with self._lock:
            # Called outside the lock and from a copy, so callbacks can (un)subscribe
            callbacks = list(self._callbacks)
        for callback in callbacks:
            try:
                callback(notify_data)
            except Exception:
                pass  # Don't let callback errors break the tunnel

    def clear(self) -> None:
        """Clear all subscribers"""
        with self._lock:
            self._callbacks.clear()


# Global notifier instance
notifier = Notifier()
