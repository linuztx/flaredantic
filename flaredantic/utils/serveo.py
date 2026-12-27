import socket
from typing import Optional

# Port 443 is for networks that block outgoing connections to port 22
SERVEO_PORTS = (22, 443)


def serveo_port(timeout: float = 3) -> Optional[int]:
    """Find a port on which the serveo SSH service can be reached, None if there is none"""
    for port in SERVEO_PORTS:
        try:
            with socket.create_connection(("serveo.net", port), timeout=timeout):
                return port
        except OSError:
            continue
    return None


def is_serveo_up() -> bool:
    """Check if serveo SSH service is up"""
    return serveo_port() is not None
