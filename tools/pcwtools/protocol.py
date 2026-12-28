"""Minimal JSON-lines client for the PCWEngine headless protocol (pcw/1) over stdio."""

from __future__ import annotations

import json
import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Iterable, Optional

PROTOCOL_NAME = "pcw/1"
PROTOCOL_VERSION = 1


class ProtocolError(RuntimeError):
    """Raised when the engine returns ok=false for a request."""

    def __init__(self, error: dict, response: dict):
        self.code = error.get("code", "unknown")
        self.hint = error.get("hint")
        super().__init__(f"{self.code}: {error.get('message', '')}")
        self.response = response


class EngineClient:
    """Spawn ``pcw-headless serve`` and talk JSON lines over stdin/stdout.

    A background reader thread demultiplexes responses (matched by request id) and
    asynchronous event notifications (collected in ``self.notifications``).
    """

    def __init__(self, exe: str | Path, scenario: Optional[str | Path] = None, source: str = "ai:agent", timeout: float = 120.0):
        self.exe = str(exe)
        self.source = source
        self.timeout = timeout
        cmd = [self.exe, "serve"]
        if scenario is not None:
            cmd += ["--scenario", str(scenario)]
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        self._next_id = 0
        self.notifications: list[dict] = []
        self._pending: list[dict] = []
        self._inbox: "queue.Queue[Optional[dict]]" = queue.Queue()
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                self._inbox.put(json.loads(line))
            except json.JSONDecodeError:
                continue
        self._inbox.put(None)

    def _next_message(self) -> Any:
        if self._pending:
            return self._pending.pop(0)
        try:
            msg = self._inbox.get(timeout=self.timeout)
        except queue.Empty:
            raise ProtocolError({"code": "timeout", "message": f"no response within {self.timeout}s"}, {})
        if msg is None:
            err = ""
            try:
                if self.proc.stderr:
                    err = self.proc.stderr.read().strip()
            except Exception:
                pass
            raise ProtocolError({"code": "engine_closed", "message": f"engine closed stdout: {err}"}, {})
        return msg

    # -- context manager -------------------------------------------------
    def __enter__(self) -> "EngineClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        if self.proc.poll() is None:
            try:
                if self.proc.stdin:
                    self.proc.stdin.close()
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()

    # -- raw protocol ----------------------------------------------------
    def send_raw(self, line: str) -> dict:
        """Send one raw JSON line; returns the first non-notification message."""
        assert self.proc.stdin
        self.proc.stdin.write(line.rstrip("\n") + "\n")
        self.proc.stdin.flush()
        while True:
            msg = self._next_message()
            if isinstance(msg, dict) and msg.get("notification") == "event":
                self.notifications.append(msg)
                continue
            return msg

    def request(self, payload: dict, source: Optional[str] = None, request_id: Optional[int] = None) -> dict:
        self._next_id += 1
        rid = self._next_id if request_id is None else request_id
        env = {
            "protocol": PROTOCOL_NAME,
            "id": rid,
            "source": source or self.source,
            "payload": payload,
        }
        first = self.send_raw(json.dumps(env, ensure_ascii=False))
        if first.get("id") != rid:
            raise ProtocolError({"code": "protocol_mismatch", "message": f"expected id {rid}, got {first.get('id')}"}, first)
        if not first.get("ok"):
            raise ProtocolError(first.get("error", {}), first)
        return first.get("result", {})

    def drain_notifications(self, wait: float = 0.05) -> list[dict]:
        """Collect event notifications that arrived after the latest response (non-blocking-ish).

        The server writes the response line first, then any event notifications it caused.
        This drains those already in flight so interactive callers can display them right away.
        """
        got: list[dict] = []
        deadline = time.time() + wait
        while True:
            remaining = deadline - time.time()
            try:
                if remaining > 0:
                    msg = self._inbox.get(timeout=min(remaining, 0.02))
                else:
                    msg = self._inbox.get_nowait()
            except queue.Empty:
                break
            if msg is None:
                self._inbox.put(None)
                break
            if isinstance(msg, dict) and msg.get("notification") == "event":
                self.notifications.append(msg)
                got.append(msg)
                deadline = time.time() + 0.01  # keep draining while notifications keep coming
            else:
                self._pending.append(msg)
                break
        return got

    # -- convenience -----------------------------------------------------
    def hello(self, client: str = "pcwtools") -> dict:
        return self.request({"op": "hello", "protocol_version": PROTOCOL_VERSION, "client": client})

    def command(self, command: dict, source: Optional[str] = None) -> dict:
        return self.request({"op": "command", "command": command}, source=source)

    def query(self, query: dict, source: Optional[str] = None) -> dict:
        return self.request({"op": "query", "query": query}, source=source)

    def step(self, ticks: int) -> dict:
        return self.command({"command": "step", "ticks": ticks})

    def telemetry(self) -> dict:
        return self.query({"query": "telemetry"})

    def events(self, **filters: Any) -> dict:
        q: dict[str, Any] = {"query": "events"}
        q.update({k: v for k, v in filters.items() if v is not None})
        return self.query(q)


def iter_lines(path: str | Path) -> Iterable[str]:
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            yield line