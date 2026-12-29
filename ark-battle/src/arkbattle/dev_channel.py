"""Low-latency NDJSON TCP client for `ArkStudioPlayer.exe --dev-port <port>`."""

from __future__ import annotations

import json
import socket
import time
from typing import Any


def pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class DevChannelError(RuntimeError):
    def __init__(self, code: str, message: str, payload: dict[str, Any] | None = None):
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.raw_message = message
        self.payload = payload or {}


class DevChannelClient:
    """Low-latency NDJSON client for ArkStudioPlayer.exe --dev-port <port>."""

    def __init__(self, port: int, host: str = "127.0.0.1", timeout: float = 30.0):
        self.host = host
        self.port = int(port)
        self.timeout = float(timeout)
        self._sock: socket.socket | None = None
        self._buf = bytearray()

    def _ensure_connected(self) -> socket.socket:
        if self._sock is not None:
            return self._sock
        s = socket.create_connection((self.host, self.port), timeout=self.timeout)
        s.settimeout(self.timeout)
        try:
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        self._sock = s
        self._buf.clear()
        return s

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
            self._buf.clear()

    def request(self, payload: dict[str, Any], *, timeout: float | None = None) -> dict[str, Any]:
        wire = (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        last_err: Exception | None = None
        for attempt in range(2):
            try:
                sock = self._ensure_connected()
                if timeout is not None:
                    sock.settimeout(timeout)
                sock.sendall(wire)
                while True:
                    nl = self._buf.find(b"\n")
                    if nl != -1:
                        line = bytes(self._buf[:nl])
                        del self._buf[: nl + 1]
                        break
                    chunk = sock.recv(65536)
                    if not chunk:
                        raise ConnectionError("DevChannel TCP connection closed by player")
                    self._buf.extend(chunk)
                resp = json.loads(line.decode("utf-8"))
                if not resp.get("ok", False):
                    raise DevChannelError(
                        str(resp.get("error") or "unknown_error"),
                        str(resp.get("message") or resp),
                        resp,
                    )
                return resp
            except TimeoutError:
                # Never silently double-wait on a socket read timeout; close so the next
                # caller gets a clean socket and surface TimeoutError immediately.
                self.close()
                raise
            except (ConnectionError, BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError) as err:
                self.close()
                last_err = err
                if attempt == 0:
                    time.sleep(0.05)
                    continue
                raise
        assert last_err is not None
        raise last_err


__all__ = [
    "DevChannelClient",
    "DevChannelError",
    "pick_free_port",
]
