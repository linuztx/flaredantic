import logging
import os
import sys
from typing import Optional

from ..__version__ import __version__

# ANSI colors for console output
GREEN = "\033[92m"
RESET = "\033[0m"

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# Global logger instance
_logger: Optional[logging.Logger] = None


def setup_logger(verbose: bool = False) -> logging.Logger:
    """Configure and return the flaredantic logger, which writes to stderr"""
    global _logger

    level = logging.DEBUG if verbose else logging.INFO
    if _logger is None:
        _logger = logging.getLogger("flaredantic")
        # The level is only set on the logger: a level on the handler as well would
        # keep hiding debug output if a later tunnel is created with verbose=True
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(fmt=LOG_FORMAT, datefmt=DATE_FORMAT))
        _logger.handlers[:] = [handler]
        _logger.setLevel(level)
        _logger.info(f"https://github.com/linuztx/flaredantic (v{__version__})")

    _logger.setLevel(level)
    return _logger


def highlight(text: str) -> str:
    """
    Color text that stands out in the log, e.g. a URL. Only on a terminal: anywhere
    else the escape codes end up in the text that gets copied or parsed.
    """
    if sys.stderr is None or not sys.stderr.isatty() or os.environ.get("NO_COLOR"):
        return text
    return f"{GREEN}{text}{RESET}"
