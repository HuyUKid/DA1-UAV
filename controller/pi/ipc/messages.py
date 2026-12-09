"""Bounded JSON-line messages shared by IPC client and server."""

import json
import time

MAX_MESSAGE_BYTES = 64 * 1024


def encode(value):
    return (json.dumps(value, separators=(',', ':'), allow_nan=False) + '\n').encode()


def receive_line(connection, timeout=None):
    """Read one bounded message, optionally within a total elapsed-time budget."""
    data = bytearray()
    deadline = None if timeout is None else time.monotonic() + timeout
    while b'\n' not in data:
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('IPC request read timed out')
            connection.settimeout(remaining)
        chunk = connection.recv(4096)
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > MAX_MESSAGE_BYTES:
            raise ValueError('IPC message exceeds 64 KiB')
    if not data:
        raise ValueError('Empty IPC request')
    return json.loads(bytes(data).split(b'\n', 1)[0].decode('utf-8'))
