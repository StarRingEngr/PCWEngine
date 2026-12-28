"""Synchronous pcw/1 JSON-lines transport to a ``pcw-headless serve`` subprocess.

All calls are thread-safe and block only the calling thread; the UI runs this layer on a
background worker so the Qt render thread never waits on engine I/O.  A dedicated reader
thread demultiplexes responses by request id and collects asynchronous event
notifications (collected separately from the request/response path).
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

PROTOCOL_NAME = "pcw/1"
PROTOCOL_VERSION = 1


class EngineError(RuntimeError):
    def __init__(self, code: str, message: str, hint: Optional[str] = None, response: Optional[dict] = None):
        self.code = code
        self.hint = hint
        self.response = response or {}
        super().__init__(f"{code}: {message}")


class EngineConnection:
    """Own one ``pcw-headless serve`` subprocess and speak pcw/1 JSON lines."""

    def __init__(
        self,
        exe: str | Path,
        scenario: Optional[str | Path] = None,
        source: str = "human:pcw_ui",
        timeout: float = 15.0,
    ):
        self.exe = str(exe)
        self.scenario = str(scenario) if scenario is not None else None
        self.source = source
        self.timeout = float(timeout)

        cmd = [self.exe, "serve"]
        if self.scenario is not None:
            cmd += ["--scenario", self.scenario]
        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self.proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creationflags,
            )
        except OSError as exc:
            raise EngineError("engine_spawn_failed", f"cannot launch {self.exe}: {exc}") from exc

        self._id_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._notify_lock = threading.Lock()
        self._next_id = 0
        self._pending: Dict[int, "queue.Queue[Optional[dict]]"] = {}
        self._notifications: List[dict] = []
        self._notify_cond = threading.Condition(self._notify_lock)
        self._stderr_tail: List[str] = []
        self._closed = False
        self._last_error: Optional[str] = None

        self._out_thread = threading.Thread(target=self._read_stdout, name="pcw-engine-stdout", daemon=True)
        self._err_thread = threading.Thread(target=self._read_stderr, name="pcw-engine-stderr", daemon=True)
        self._out_thread.start()
        self._err_thread.start()

    # ------------------------------------------------------------------ background readers
    def _read_stdout(self) -> None:
        assert self.proc.stdout is not None
        try:
            for line in self.proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if msg.get("notification") == "event" and isinstance(msg.get("event"), dict):
                    with self._notify_cond:
                        self._notifications.append(msg["event"])
                        self._notify_cond.notify_all()
                    continue
                rid = msg.get("id")
                with self._pending_lock:
                    waiter = self._pending.pop(rid, None) if isinstance(rid, int) else None
                if waiter is not None:
                    waiter.put(msg)
        finally:
            with self._pending_lock:
                self._closed = True
                waiters = list(self._pending.values())
                self._pending.clear()
            for waiter in waiters:
                waiter.put(None)
            with self._notify_cond:
                self._notify_cond.notify_all()

    def _read_stderr(self) -> None:
        assert self.proc.stderr is not None
        for line in self.proc.stderr:
            text = line.rstrip()
            if not text:
                continue
            self._stderr_tail.append(text)
            if len(self._stderr_tail) > 80:
                del self._stderr_tail[:-80]

    def stderr_tail(self) -> str:
        return "\n".join(self._stderr_tail[-10:])

    # ------------------------------------------------------------------ protocol
    def request(self, payload: dict, source: Optional[str] = None, timeout: Optional[float] = None) -> dict:
        if self.proc.poll() is not None:
            raise EngineError(
                "engine_exited",
                f"engine process exited with code {self.proc.returncode}: {self.stderr_tail()}",
            )
        with self._id_lock:
            self._next_id += 1
            rid = self._next_id
        waiter: "queue.Queue[Optional[dict]]" = queue.Queue(maxsize=1)
        with self._pending_lock:
            if self._closed:
                raise EngineError("engine_closed", f"engine closed stdout: {self.stderr_tail()}")
            self._pending[rid] = waiter
        env = {
            "protocol": PROTOCOL_NAME,
            "id": rid,
            "source": source or self.source,
            "payload": payload,
        }
        line = json.dumps(env, ensure_ascii=False, separators=(",", ":")) + "\n"
        try:
            with self._write_lock:
                assert self.proc.stdin is not None
                self.proc.stdin.write(line)
                self.proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            with self._pending_lock:
                self._pending.pop(rid, None)
            raise EngineError("engine_write_failed", f"cannot write to engine: {exc}; {self.stderr_tail()}") from exc

        wait_time = self.timeout if timeout is None else float(timeout)
        try:
            msg = waiter.get(timeout=wait_time)
        except queue.Empty:
            with self._pending_lock:
                self._pending.pop(rid, None)
            raise EngineError("engine_timeout", f"no response to request {rid} within {wait_time}s")
        if msg is None:
            raise EngineError("engine_closed", f"engine closed stdout: {self.stderr_tail()}")
        if msg.get("id") != rid:
            raise EngineError("protocol_mismatch", f"expected response id {rid}, got {msg.get('id')}", response=msg)
        if not msg.get("ok"):
            err = msg.get("error") or {}
            raise EngineError(str(err.get("code", "engine_error")), str(err.get("message", "")), err.get("hint"), msg)
        result = msg.get("result")
        return result if isinstance(result, dict) else ({} if result is None else {"value": result})

    def hello(self, client: str = "pcw_ui") -> dict:
        return self.request({"op": "hello", "protocol_version": PROTOCOL_VERSION, "client": client})

    def part_catalog(self) -> dict:
        return self.request({"op": "query", "query": {"query": "part_catalog"}})

    def command(self, command: dict, source: Optional[str] = None) -> dict:
        return self.request({"op": "command", "command": command}, source=source)

    def query(self, query: dict, source: Optional[str] = None) -> dict:
        return self.request({"op": "query", "query": query}, source=source)

    def batch(self, ops: List[dict], source: Optional[str] = None) -> List[dict]:
        """Send a batch; returns per-op result entries ``{"ok":..., "result"/"error"}``."""
        res = self.request({"op": "batch", "ops": ops}, source=source)
        items = res.get("results")
        if not isinstance(items, list):
            raise EngineError("protocol_error", "batch response missing results list", response=res)
        return items

    # ------------------------------------------------------------------ notifications
    def pop_notifications(self) -> List[dict]:
        with self._notify_lock:
            out = list(self._notifications)
            self._notifications.clear()
        return out

    def wait_notifications(self, timeout: float = 0.02) -> List[dict]:
        """Briefly wait for already-in-flight notifications, then drain them."""
        deadline = time.monotonic() + max(0.0, timeout)
        with self._notify_cond:
            while not self._notifications:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return []
                self._notify_cond.wait(remaining)
            out = list(self._notifications)
            self._notifications.clear()
        return out

    # ------------------------------------------------------------------ lifecycle
    def close(self) -> None:
        proc = self.proc
        if proc.poll() is None:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=2.0)
                except Exception:
                    pass
        with self._pending_lock:
            self._closed = True
            waiters = list(self._pending.values())
            self._pending.clear()
        for waiter in waiters:
            try:
                waiter.put_nowait(None)
            except Exception:
                pass

    def __enter__(self) -> "EngineConnection":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()