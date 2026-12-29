"""Adapter to the core v3 craft editing service (`pcw-headless craft-serve`) — pure Python.

The designer app is **only** allowed to edit a vehicle through this service:
``open / get_state / add_part / move_part / remove_part / set_property / set_stage_plan /
undo / redo / save / save_as / close / quit`` (fixed op names, contract in
``agent_docs/03_core_engine_v3.md`` §4).  Every successful mutation returns the complete
updated ``craft``, ``analysis``, ``validation``, ``can_undo`` / ``can_redo`` and a bumped
``revision``; the UI renders exactly that payload and never edits JSON or computes
mass / thrust / TWR / Δv / stage behaviour locally.

The part catalog (``part_catalog`` with ``property_schema`` and ``attachment_nodes``) is
static reference data owned by the core.  ``craft-serve`` does not (yet) expose it, so
:func:`fetch_catalog` tries a one-shot, **static** ``pcw-headless serve --script`` read of
the ``part_catalog`` query (hello + query + quit; no simulation loop, no EngineDriver, no
event stream).  When craft-serve gains a catalog op the client will prefer it automatically.

JNO import is delegated to the ``tools.pcwformats`` CLI (UI never parses XML).
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROTOCOL_NAME = "pcw/1"
CRAFT_FORMAT = "pcw.craft/1"


def repo_root_from_here() -> Path:
    return Path(__file__).resolve().parents[2]


def locate_headless(exe: Optional[str | Path] = None, root: Optional[Path] = None) -> Optional[Path]:
    if exe:
        p = Path(exe)
        return p if p.exists() else None
    root = Path(root) if root is not None else repo_root_from_here()
    suffix = ".exe" if sys.platform.startswith("win") else ""
    for rel in (("target", "release"), ("target", "debug")):
        c = root.joinpath(*rel) / f"pcw-headless{suffix}"
        if c.exists():
            return c
    return None


class CraftServeError(RuntimeError):
    def __init__(self, code: str, message: str, *, response: Optional[dict] = None) -> None:
        self.code = str(code or "craft_serve_error")
        self.message = str(message or "")
        self.response = response or {}
        super().__init__(f"{self.code}: {self.message}")

    def friendly(self) -> str:
        """Chinese status text for the designer status strip (keeps the core error code)."""
        table = {
            "node_occupied": "接口节点已被占用",
            "node_not_found": "接口节点不存在",
            "incompatible_interface": "接口不兼容（类型/尺寸不匹配）",
            "has_children": "该零件仍有子零件（需启用级联删除）",
            "cannot_remove_root": "不能删除根零件",
            "not_found": "找不到指定的零件",
            "cycle": "不能把零件移动到自身的子树中",
            "invalid_property": "属性值无效",
            "property_not_editable": "该属性不可编辑",
            "invalid_stage_plan": "分级计划无效",
            "no_craft": "尚未打开载具",
            "no_path": "未指定保存路径（请使用另存为）",
            "unknown_op": "核心 craft-serve 不支持该操作",
            "io_error": "读写文件失败",
            "invalid_json": "车辆文件不是有效 JSON",
            "invalid_craft": "载具数据无效",
            "no_root": "载具没有根零件",
            "root_exists": "载具已存在根零件",
            "undo_empty": "没有可撤销的操作",
            "redo_empty": "没有可重做的操作",
        }
        zh = table.get(self.code)
        return f"{zh}（{self.code}：{self.message}）" if zh else f"{self.code}：{self.message}"


class CraftServeClient:
    """Synchronous JSON-Lines client for one ``pcw-headless craft-serve`` process."""

    def __init__(self, exe: str | Path, cwd: Optional[str | Path] = None, timeout: float = 15.0) -> None:
        self.exe = str(exe)
        self.cwd = str(cwd) if cwd is not None else None
        self.timeout = float(timeout)
        self.proc: Optional[subprocess.Popen] = None
        self._next_id = 0
        self._lock = threading.Lock()
        self._responses: "queue.Queue[Optional[dict]]" = queue.Queue()
        self._stash: Dict[int, dict] = {}
        self._reader: Optional[threading.Thread] = None
        self._stderr_tail: List[str] = []
        self.ready: bool = False
        self.reason: str = ""
        # last known server state (only ever taken from core responses)
        self.revision: int = 0
        self.craft: Optional[Dict[str, Any]] = None
        self.analysis: Optional[Dict[str, Any]] = None
        self.validation: Dict[str, Any] = {"errors": [], "warnings": []}
        self.can_undo: bool = False
        self.can_redo: bool = False
        self.active_path: Optional[str] = None
        self.saved_path: Optional[str] = None
        self.last_error: Optional[CraftServeError] = None

    # ------------------------------------------------------------------ process lifecycle
    def start(self, craft_path: Optional[str | Path] = None) -> bool:
        """Spawn the service.  Never raises: sets ``ready=False`` + ``reason`` when unavailable."""
        self.ready = False
        if not Path(self.exe).exists():
            self.reason = f"未找到核心程序：{self.exe}"
            return False
        cmd = [self.exe, "craft-serve"]
        if craft_path is not None:
            cmd += ["--craft", str(craft_path)]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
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
                cwd=self.cwd,
                creationflags=creationflags,
            )
        except OSError as exc:
            self.reason = f"无法启动 craft-serve：{exc}"
            return False
        self._reader = threading.Thread(target=self._read_stdout, name="pcw-craft-serve", daemon=True)
        self._reader.start()
        threading.Thread(target=self._read_stderr, name="pcw-craft-serve-err", daemon=True).start()
        # handshake: get_state (a fresh service answers ok:false no_craft, which still proves the protocol)
        try:
            resp = self._raw_request("get_state", timeout=6.0)
        except CraftServeError as exc:
            self.reason = f"核心 craft-serve 未就绪：{exc.message or exc.code}"
            if self.proc.poll() is not None:
                self.reason = f"核心不支持 craft-serve（退出码 {self.proc.returncode}）"
            self.close()
            return False
        except Exception as exc:
            self.reason = f"核心 craft-serve 无响应：{exc}"
            self.close()
            return False
        self.ready = True
        self.reason = ""
        if resp.get("ok"):
            self._absorb(resp)
        return True

    def _read_stdout(self) -> None:
        assert self.proc is not None and self.proc.stdout is not None
        try:
            for line in self.proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(msg, dict):
                    self._responses.put(msg)
        finally:
            self._responses.put(None)

    def _read_stderr(self) -> None:
        assert self.proc is not None and self.proc.stderr is not None
        try:
            for line in self.proc.stderr:
                self._stderr_tail.append(line.rstrip())
                del self._stderr_tail[:-20]
        except Exception:
            pass

    def close(self) -> None:
        proc = self.proc
        self.proc = None
        self.ready = False
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin is not None:
                proc.stdin.write(json.dumps({"id": 0, "op": "quit"}) + "\n")
                proc.stdin.flush()
        except Exception:
            pass
        try:
            proc.wait(timeout=1.5)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass

    def stderr_tail(self) -> str:
        return " | ".join(self._stderr_tail[-5:])

    # ------------------------------------------------------------------ transport
    def _raw_request(self, op: str, timeout: Optional[float] = None, **fields: Any) -> dict:
        if self.proc is None or self.proc.poll() is not None:
            raise CraftServeError("service_not_running", "craft-serve 进程未运行")
        with self._lock:
            self._next_id += 1
            rid = self._next_id
            payload: Dict[str, Any] = {"id": rid, "op": op}
            payload.update(fields)
            line = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
            try:
                assert self.proc.stdin is not None
                self.proc.stdin.write(line)
                self.proc.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                raise CraftServeError("service_write_failed", f"写入 craft-serve 失败：{exc}") from exc
        if rid in self._stash:
            return self._stash.pop(rid)
        wait = self.timeout if timeout is None else float(timeout)
        deadline = time.monotonic() + wait
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CraftServeError("service_timeout", f"craft-serve 在 {wait:.1f}s 内未响应 op={op}")
            try:
                msg = self._responses.get(timeout=remaining)
            except queue.Empty:
                raise CraftServeError("service_timeout", f"craft-serve 在 {wait:.1f}s 内未响应 op={op}")
            if msg is None:
                raise CraftServeError("service_closed", f"craft-serve 已退出：{self.stderr_tail()}")
            mid = msg.get("id")
            if mid == rid:
                return msg
            if isinstance(mid, int):
                if mid > rid:
                    self._stash[mid] = msg
                else:
                    # stale response to an earlier (timed-out) request: drop it
                    continue

    def _absorb(self, resp: dict) -> dict:
        """Update cached state from a successful core response (single source of truth)."""
        if "revision" in resp:
            try:
                self.revision = int(resp["revision"])
            except (TypeError, ValueError):
                pass
        if isinstance(resp.get("craft"), dict):
            self.craft = resp["craft"]
        if isinstance(resp.get("analysis"), dict):
            self.analysis = resp["analysis"]
        if isinstance(resp.get("validation"), dict):
            self.validation = resp["validation"]
        if "can_undo" in resp:
            self.can_undo = bool(resp.get("can_undo"))
        if "can_redo" in resp:
            self.can_redo = bool(resp.get("can_redo"))
        return resp

    def request(self, op: str, timeout: Optional[float] = None, **fields: Any) -> dict:
        try:
            resp = self._raw_request(op, timeout=timeout, **fields)
        except CraftServeError as exc:
            self.last_error = exc
            raise
        if not resp.get("ok"):
            err = resp.get("error") if isinstance(resp.get("error"), dict) else {}
            exc = CraftServeError(str(err.get("code", "craft_error")), str(err.get("message", "")), response=resp)
            self.last_error = exc
            # failed operations never change revision / craft / undo stacks
            raise exc
        self.last_error = None
        return self._absorb(resp)

    # ------------------------------------------------------------------ typed ops (names fixed by §4)
    def open(self, path: str | Path) -> dict:
        p = Path(path)
        if not p.is_absolute() and self.cwd:
            p = Path(self.cwd) / p
        resp = self.request("open", path=str(p))
        self.active_path = str(p)
        self.saved_path = str(p)
        return resp

    def open_craft(self, craft: Dict[str, Any]) -> dict:
        resp = self.request("open", craft=craft)
        self.active_path = None
        self.saved_path = None
        return resp

    def get_state(self) -> dict:
        resp = self.request("get_state")
        if self.craft is None and isinstance(resp.get("craft"), dict):
            self.craft = resp["craft"]
        return resp

    def add_part(self, def_id: str, attach_to: Optional[Dict[str, Any]] = None, property_overrides: Optional[Dict[str, Any]] = None, as_root: bool = False) -> dict:
        fields: Dict[str, Any] = {"def": str(def_id)}
        if attach_to is not None:
            fields["attach_to"] = attach_to
        if property_overrides:
            fields["property_overrides"] = property_overrides
        if as_root:
            fields["as_root"] = True
        return self.request("add_part", **fields)

    def move_part(self, uid: int, attach_to: Dict[str, Any]) -> dict:
        return self.request("move_part", uid=int(uid), attach_to=attach_to)

    def remove_part(self, uid: int, cascade: bool = False) -> dict:
        return self.request("remove_part", uid=int(uid), cascade=bool(cascade))

    def set_property(self, uid: int, key: str, value: Any) -> dict:
        return self.request("set_property", uid=int(uid), key=str(key), value=value)

    def set_stage_plan(self, stage_plan: List[Dict[str, Any]]) -> dict:
        return self.request("set_stage_plan", stage_plan=stage_plan)

    def undo(self) -> dict:
        return self.request("undo")

    def redo(self) -> dict:
        return self.request("redo")

    def save(self, path: Optional[str | Path] = None) -> dict:
        if path is None:
            resp = self.request("save")
            if self.active_path:
                self.saved_path = self.active_path
            return resp
        return self.save_as(path)

    def save_as(self, path: str | Path) -> dict:
        p = Path(path)
        if not p.is_absolute() and self.cwd:
            p = Path(self.cwd) / p
        resp = self.request("save_as", path=str(p))
        self.active_path = str(p)
        self.saved_path = str(p)
        return resp


# ---------------------------------------------------------------------- static catalog
def fetch_catalog(exe: str | Path, cwd: Optional[str | Path] = None, timeout: float = 20.0) -> Dict[str, Any]:
    """Read the core-owned ``part_catalog`` (property_schema + attachment_nodes) once.

    Uses a one-shot ``pcw-headless serve --script`` exchange (hello → query part_catalog →
    quit) that terminates immediately: no simulation is advanced, no frames/events are
    consumed and no EngineDriver is created.  Raises :class:`CraftServeError` on failure.
    """
    script_lines = [
        {"protocol": PROTOCOL_NAME, "id": 1, "source": "human:pcw_ui_design", "payload": {"op": "hello", "protocol_version": 1, "client": "pcw_ui_design"}},
        {"protocol": PROTOCOL_NAME, "id": 2, "source": "human:pcw_ui_design", "payload": {"op": "query", "query": {"query": "part_catalog"}}},
        {"protocol": PROTOCOL_NAME, "id": 3, "source": "human:pcw_ui_design", "payload": {"op": "quit"}},
    ]
    fd, script_path = tempfile.mkstemp(prefix="pcw_catalog_", suffix=".jsonl")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            for line in script_lines:
                fh.write(json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            out = subprocess.run(
                [str(exe), "serve", "--script", script_path],
                cwd=str(cwd) if cwd is not None else None,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=creationflags,
            )
        except Exception as exc:
            raise CraftServeError("catalog_failed", f"无法读取零件目录：{exc}") from exc
        catalog: Optional[Dict[str, Any]] = None
        for raw in (out.stdout or "").splitlines():
            raw = raw.strip()
            if not raw:
                continue
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(msg, dict) or not msg.get("ok"):
                continue
            result = msg.get("result")
            if isinstance(result, dict) and isinstance(result.get("parts"), list):
                catalog = result
        if catalog is None:
            raise CraftServeError("catalog_unavailable", f"核心未返回 part_catalog（退出码 {out.returncode}）")
        return catalog
    finally:
        try:
            os.remove(script_path)
        except OSError:
            pass


# ---------------------------------------------------------------------- JNO import CLI
def run_pcwformats_import(xml_path: str | Path, out_path: str | Path, root: Optional[Path] = None, timeout: float = 180.0) -> Tuple[bool, str]:
    """Convert a JNO XML file to a native ``pcw.craft/1`` package via ``tools.pcwformats`` CLI.

    The UI never parses XML itself; the converter is the only XML consumer.
    """
    root = Path(root) if root is not None else repo_root_from_here()
    py = sys.executable
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        res = subprocess.run(
            [py, "-m", "tools.pcwformats", "compile", str(xml_path), "-o", str(out_path)],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
            creationflags=creationflags,
        )
    except Exception as exc:
        return False, f"无法调用 tools.pcwformats：{exc}"
    tail = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
    lines = [l for l in tail.splitlines() if l.strip()]
    summary = " | ".join(lines[-4:]) if lines else ""
    if res.returncode != 0 or not Path(out_path).exists():
        return False, f"JNO 导入失败（退出码 {res.returncode}）：{summary}"
    return True, summary