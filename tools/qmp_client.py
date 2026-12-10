"""Minimal synchronous QMP client for model-level QEMU tests."""

import json
import socket
from typing import Any


class QMPClient:
    """Small synchronous QMP client; used only by the bridge's main thread."""

    def __init__(self, path: str):
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.settimeout(3)
        self.socket.connect(path)
        self.reader = self.socket.makefile("r", encoding="utf-8")
        self._read_object()  # greeting
        self.execute("qmp_capabilities")

    def _read_object(self) -> dict[str, Any]:
        while True:
            value = json.loads(self.reader.readline())
            if "event" not in value:
                return value

    def execute(self, command: str, arguments: dict[str, Any] | None = None) -> Any:
        request: dict[str, Any] = {"execute": command}
        if arguments is not None:
            request["arguments"] = arguments
        self.socket.sendall((json.dumps(request) + "\r\n").encode())
        response = self._read_object()
        if "error" in response:
            raise RuntimeError(f"QMP {command}: {response['error']}")
        return response.get("return")

    def set_property(self, path: str, name: str, value: Any) -> None:
        self.execute("qom-set", {"path": path, "property": name, "value": value})

    def get_property(self, path: str, name: str) -> Any:
        return self.execute("qom-get", {"path": path, "property": name})

    def close(self) -> None:
        self.reader.close()
        self.socket.close()

