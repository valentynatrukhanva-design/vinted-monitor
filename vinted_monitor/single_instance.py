"""Only one copy of the program may run: two copies would post every card twice."""
from __future__ import annotations

import socket
import sys

PORT = 47613


def acquire(port: int = PORT) -> socket.socket | None:
    """Hold a local port for the program's lifetime. None means another copy is running."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if sys.platform == "win32":
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        s.bind(("127.0.0.1", port))
        s.listen(1)
    except OSError:
        s.close()
        return None
    return s
