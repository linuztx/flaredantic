import os
from abc import ABC
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Dict, Type, TypeVar, get_type_hints

from ..core.exceptions import ConfigError

T = TypeVar("T", bound="BaseConfig")

# What a tunnel can carry:
#   http   A local server that speaks HTTP. Visitors get an https:// URL.
#   https  The same for a local server that speaks HTTPS itself, self-signed is fine
#   tcp    Any TCP service, e.g. a database or SSH. The address is host:port.
#   tls    TCP that stays encrypted all the way to the local server, which brings
#          its own certificate. The address is host:port.
PROTOCOLS = ("http", "https", "tcp", "tls")


def flaredantic_home() -> Path:
    """
    Directory for everything flaredantic keeps: $FLAREDANTIC_HOME, or ~/.flaredantic
    """
    home = os.environ.get("FLAREDANTIC_HOME")
    try:
        return Path(home).expanduser().absolute() if home else Path.home() / ".flaredantic"
    except RuntimeError as e:
        raise ConfigError(f"{e} Set FLAREDANTIC_HOME to a directory to use instead of ~/.flaredantic") from e


@dataclass
class BaseConfig(ABC):
    """Base configuration for all tunnel implementations"""
    port: int
    bin_dir: Path = field(default_factory=flaredantic_home)
    timeout: int = 30
    verbose: bool = False

    def __post_init__(self) -> None:
        try:
            self.port = int(self.port)
        except (TypeError, ValueError):
            raise ConfigError(f"Invalid port: {self.port!r}") from None
        if not 1 <= self.port <= 65535:
            raise ConfigError(f"Invalid port: {self.port} (must be 1 to 65535)")
        self.bin_dir = Path(self.bin_dir).expanduser().absolute()

    @classmethod
    def from_options(cls: Type[T], options: Dict[str, Any]) -> T:
        """
        Create a configuration from a dict. Numbers and yes or no can be text, as they
        are on the command line or in a web form.

        Raises:
            ConfigError: If there is no such option, or its value is wrong
        """
        types = get_type_hints(cls)
        names = [field.name for field in fields(cls)]
        unknown = [name for name in options if name not in names]
        if unknown:
            raise ConfigError(f"Unknown option: {', '.join(unknown)} (available: {', '.join(names)})")
        return cls(**{
            name: _from_text(name, value, types[name]) if isinstance(value, str) else value
            for name, value in options.items()
        })


def _from_text(name: str, text: str, wanted: Any) -> Any:
    try:
        if wanted is bool:
            return {"true": True, "yes": True, "1": True, "false": False, "no": False, "0": False}[text.lower()]
        return int(text) if wanted is int else text
    except (KeyError, ValueError):
        expected = "true or false" if wanted is bool else "a number"
        raise ConfigError(f"Invalid {name}: {text!r} (must be {expected})") from None
