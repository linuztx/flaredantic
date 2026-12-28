import os
import socket
import struct
from typing import Optional


def name_exists(name: str, name_server: str, timeout: float = 2) -> Optional[bool]:
    """
    Ask a name server that is in charge of a name whether that exists. A resolver would
    remember a no for a while, and give the same answer to everyone else who uses it.

    Returns:
        None if it can't be asked. Some networks only let their own resolver answer, which
        doesn't count either.
    """
    labels = b"".join(bytes([len(label)]) + label.encode() for label in name.split("."))
    # One question, without asking for recursion: is there an address (A) on the internet (IN)
    query = os.urandom(2) + struct.pack(">5H", 0, 1, 0, 0, 0) + labels + b"\0" + struct.pack(">2H", 1, 1)
    try:
        family, kind, _, _, address = socket.getaddrinfo(name_server, 53, type=socket.SOCK_DGRAM)[0]
        with socket.socket(family, kind) as connection:
            connection.settimeout(timeout)
            connection.connect(address)
            connection.send(query)
            answer = connection.recv(512)
        flags, _, answers = struct.unpack(">3H", answer[2:8])
    except (OSError, struct.error):
        return None
    is_in_charge = flags & 0x0400
    return answers > 0 if is_in_charge else None
