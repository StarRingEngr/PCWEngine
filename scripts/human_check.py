#!/usr/bin/env python3
"""PCWEngine 人工介入预检脚本（标准库 Python 3.9+，Windows / Linux / macOS）。

用途：在人工开始验收前，一条命令把「自动化可验证的一切」重新跑一遍并给出清单：
  1. 环境与 release 产物（必要时自动 cargo build --release --workspace）
  2. cargo test --workspace（默认执行；--fast 可跳过）
  3. pcw-headless verify -> reports/verification_report.{md,json} 并核对 8/8、草案标注
  4. 场景导出、run（含 scenario.commands 脚本）、record/replay 一致性
  5. serve --script 协议演示（版本协商、权限默认拒绝、批量、未知操作）
  6. pcwtools EngineClient 交互协议 + 人工授权 + 审计
  7. C ABI 实际加载调用（ctypes 加载 pcw_protocol.dll/.so/.dylib）
  8. 交互式 REPL 冒烟（python -m pcwtools repl）
  9. serve --tcp 真实 TCP 套接字协议往返
  10. 写出 reports/human_check_report.md 与 reports/human_signoff_template.md

用法（仓库根目录）:
    python scripts/human_check.py            # 完整预检（约 1–3 分钟，首次编译更久）
    python scripts/human_check.py --fast     # 跳过 cargo test，只跑已构建二进制与脚本
退出码：0 = 全部 PASS（人工可介入）；1 = 存在 FAIL。
"""

from __future__ import annotations

import argparse
import ctypes
import datetime
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Optional

SCRIPT_ROOT = Path(__file__).resolve().parents[1]
if str(SCRIPT_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(SCRIPT_ROOT / "tools"))

from pcwtools.protocol import EngineClient, ProtocolError  # noqa: E402

# CI runners on Windows may default stdout/stderr to a legacy code page; always emit UTF-8.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def run_cmd(cmd: list[str], cwd: Path, timeout: int = 900, stdin_text: Optional[str] = None, env_extra: Optional[dict[str, str]] = None) -> tuple[int, str, str]:
    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    if env_extra:
        env.update(env_extra)
    try:
        p = subprocess.run(
            cmd,
            cwd=str(cwd),
            input=stdin_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
        )
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        return 124, (e.stdout or "") if isinstance(e.stdout, str) else "", f"timeout after {timeout}s"
    except FileNotFoundError as e:
        return 127, "", f"command not found: {e}"


def find_exe(root: Path, explicit: Optional[str]) -> Path:
    if explicit:
        p = Path(explicit)
        return p if p.is_absolute() else (root / p)
    for name in ("pcw-headless.exe", "pcw-headless"):
        for profile in ("release", "debug"):
            p = root / "target" / profile / name
            if p.exists():
                return p
    return root / "target" / "release" / ("pcw-headless.exe" if os.name == "nt" else "pcw-headless")


def find_protocol_lib(root: Path) -> Optional[Path]:
    rel = root / "target" / "release"
    if sys.platform.startswith("win"):
        names = ["pcw_protocol.dll"]
    elif sys.platform == "darwin":
        names = ["libpcw_protocol.dylib"]
    else:
        names = ["libpcw_protocol.so"]
    for n in names:
        p = rel / n
        if p.exists():
            return p
    return None


class Checker:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def run(self, cid: str, name: str, fn: Callable[[], tuple[str, str]]) -> bool:
        t0 = time.time()
        try:
            status, detail = fn()
        except Exception as e:  # noqa: BLE001
            status, detail = "FAIL", f"{type(e).__name__}: {e}"
        if status not in ("PASS", "FAIL", "SKIP"):
            status = "FAIL"
        dur = round((time.time() - t0) * 1000.0, 1)
        row = {"id": cid, "name": name, "status": status, "detail": detail, "duration_ms": dur}
        self.rows.append(row)
        print(f"[{status}] {cid} {name} — {detail}")
        return status in ("PASS", "SKIP")

    @property
    def counts(self) -> dict[str, int]:
        c = {"PASS": 0, "FAIL": 0, "SKIP": 0}
        for r in self.rows:
            c[r["status"]] = c.get(r["status"], 0) + 1
        return c


def c_abi_check(lib_path: Path, root: Path) -> tuple[str, str]:
    """Load the protocol shared library with ctypes and drive the full C ABI lifecycle."""
    lib = ctypes.CDLL(str(lib_path))
    c_void_p, c_char_p, c_uint32 = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32
    lib.pcw_protocol_version.restype = c_uint32
    lib.pcw_protocol_name.restype = c_char_p
    lib.pcw_create.argtypes = [c_char_p]
    lib.pcw_create.restype = c_void_p
    lib.pcw_destroy.argtypes = [c_void_p]
    lib.pcw_destroy.restype = None
    lib.pcw_request.argtypes = [c_void_p, c_char_p]
    lib.pcw_request.restype = c_void_p
    lib.pcw_drain_events.argtypes = [c_void_p]
    lib.pcw_drain_events.restype = c_void_p
    lib.pcw_last_error.argtypes = [c_void_p]
    lib.pcw_last_error.restype = c_void_p
    lib.pcw_string_free.argtypes = [c_void_p]
    lib.pcw_string_free.restype = None

    def take_json(ptr: Any) -> Any:
        if not ptr:
            raise RuntimeError("C ABI returned NULL string")
        try:
            raw = ctypes.cast(ptr, c_char_p).value
            return json.loads(raw.decode("utf-8") if raw else "")
        finally:
            lib.pcw_string_free(ptr)

    ver = int(lib.pcw_protocol_version())
    name = lib.pcw_protocol_name().decode("utf-8") if lib.pcw_protocol_name() else ""
    assert ver == 1, f"pcw_protocol_version() = {ver}, expected 1"
    assert name == "pcw/1", f"pcw_protocol_name() = {name!r}, expected 'pcw/1'"

    scenario_json = (root / "scenarios" / "rocket_assembly_launch.json").read_bytes()
    handle = lib.pcw_create(scenario_json)
    assert handle, "pcw_create returned NULL"

    def request(rid: int, payload: dict, source: str = "ai:check") -> Any:
        line = json.dumps({"protocol": "pcw/1", "id": rid, "source": source, "payload": payload}, ensure_ascii=False).encode("utf-8")
        return take_json(lib.pcw_request(handle, line))

    hello = request(1, {"op": "hello", "protocol_version": 1, "client": "ctypes-human-check"})
    assert hello.get("ok") is True and hello["result"]["protocol"] == "pcw/1", f"hello failed: {hello}"
    assert hello["result"]["scenario_loaded"] is True and hello["result"]["scenario"] == "rocket_assembly_launch"

    throttle = request(2, {"op": "command", "command": {"command": "send_input", "entity": 1, "throttle": 1.0}})
    assert throttle.get("ok") is True, f"send_input failed: {throttle}"
    stepped = request(3, {"op": "command", "command": {"command": "step", "ticks": 30}})
    assert stepped.get("ok") is True and stepped["result"]["tick"] == 30, f"step failed: {stepped}"

    events = take_json(lib.pcw_drain_events(handle))
    assert isinstance(events, list) and len(events) >= 1, f"expected queued events, got {events}"
    assert all(ev.get("notification") == "event" for ev in events), f"bad notification shape: {events[:1]}"
    events_empty = take_json(lib.pcw_drain_events(handle))
    assert events_empty == [], f"second drain should be empty, got {events_empty}"

    derived = request(4, {"op": "query", "query": {"query": "derived", "entity": 1}})
    assert derived.get("ok") is True and derived["result"].get("altitude_m", 0.0) > 2.0, f"expected lift-off altitude, got {derived}"
    assert derived["result"].get("landed") is False

    denied = request(5, {"op": "command", "command": {"command": "set_state", "entity": 1, "mass": 800.0}})
    assert denied.get("ok") is False and denied["error"]["code"] == "permission_denied", f"expected permission_denied: {denied}"
    err_ptr = lib.pcw_last_error(handle)
    assert err_ptr, "pcw_last_error returned NULL"
    last_err = ctypes.cast(err_ptr, c_char_p).value.decode("utf-8")
    lib.pcw_string_free(err_ptr)
    assert "state_modify" in last_err, f"last_error not informative: {last_err!r}"

    granted = request(6, {"op": "command", "command": {"command": "grant_permission", "permission": "state_modify", "grant": True, "reason": "ctypes check"}}, source="human:check")
    assert granted.get("ok") is True, f"human grant failed: {granted}"
    allowed = request(7, {"op": "command", "command": {"command": "set_state", "entity": 1, "mass": 812.5}})
    assert allowed.get("ok") is True and abs(allowed["result"]["mass"] - 812.5) < 1e-9, f"set_state after grant failed: {allowed}"

    null_resp = take_json(lib.pcw_request(None, b"{}"))
    assert null_resp.get("ok") is False and null_resp["error"]["code"] == "invalid_handle", f"null handle guard failed: {null_resp}"

    lib.pcw_destroy(handle)
    lib.pcw_destroy(None)  # must be a safe no-op

    # Invalid scenario JSON: handle still returned; hello says no scenario loaded; last_error explains.
    h2 = lib.pcw_create(b"{not a scenario")
    assert h2, "pcw_create should still return a handle for invalid scenario JSON"
    try:
        err_ptr = lib.pcw_last_error(h2)
        msg = ctypes.cast(err_ptr, c_char_p).value.decode("utf-8")
        lib.pcw_string_free(err_ptr)
        assert "failed to load scenario" in msg, f"unexpected last_error: {msg!r}"
        line = json.dumps({"protocol": "pcw/1", "id": 1, "source": "ai:check", "payload": {"op": "hello"}}).encode("utf-8")
        r2 = take_json(lib.pcw_request(h2, line))
        assert r2.get("ok") is True and r2["result"]["scenario_loaded"] is False
    finally:
        lib.pcw_destroy(h2)
    return "PASS", f"{lib_path.name}: pcw/1 v1；hello/step/通知/默认拒绝/人工授权/错误处理 全部正常"


def repl_smoke(exe: Path, root: Path) -> tuple[str, str]:
    scen = root / "scenarios" / "rocket_assembly_launch.json"
    lines = "\n".join(
        [
            "hello",
            "throttle 1 1.0",
            "step 40",
            "derived 1",
            "set_state 1 mass=800",
            "grant state_modify",
            "set_state 1 mass=800",
            "audit 10",
            "record show",
            "quit",
        ]
    ) + "\n"
    env_extra = {"PYTHONPATH": str(root / "tools"), "PYTHONUTF8": "1"}
    code, out, err = run_cmd(
        [sys.executable, "-m", "pcwtools", "repl", "--scenario", str(scen)],
        cwd=root,
        timeout=120,
        stdin_text=lines,
        env_extra=env_extra,
    )
    assert code == 0, f"repl exited {code}; stderr={err[:300]}"
    checks = {
        "会话就绪": "会话就绪" in out,
        "推进": "已推进 40 tick" in out,
        "默认拒绝": "[协议错误] permission_denied" in out,
        "人工授权": "granted=['read_only', 'control', 'state_modify']" in out,
        "授权后修改成功": "set_state 成功: 实体 1 当前质量 800.0 kg" in out,
        "审计": "allowed=True" in out and "allowed=False" in out,
        "正常退出": "已退出人工控制台" in out,
    }
    missing = [k for k, v in checks.items() if not v]
    assert not missing, f"REPL 输出缺少预期: {missing}; stderr={err[:200]}"
    return "PASS", "REPL 管道冒烟通过：hello / throttle / step / derived / 默认拒绝 / grant / set_state / audit / quit"


def tcp_smoke(exe: Path, root: Path) -> tuple[str, str]:
    """Spawn `pcw-headless serve --tcp` and drive a real JSON-lines session over loopback."""
    scen = root / "scenarios" / "rocket_assembly_launch.json"
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    proc = subprocess.Popen(
        [str(exe), "serve", "--scenario", str(scen), "--tcp", f"127.0.0.1:{port}"],
        cwd=str(root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    conn: Optional[socket.socket] = None
    try:
        deadline = time.time() + 15.0
        last_err: Optional[Exception] = None
        while time.time() < deadline:
            if proc.poll() is not None:
                _, serr = proc.communicate(timeout=2)
                raise AssertionError(f"serve --tcp exited early ({proc.returncode}): {serr[-300:]}")
            try:
                candidate = socket.create_connection(("127.0.0.1", port), timeout=1.0)
                conn = candidate
                break
            except OSError as e:  # listener not up yet
                last_err = e
                time.sleep(0.1)
        if conn is None:
            raise AssertionError(f"could not connect to 127.0.0.1:{port}: {last_err}")
        conn.settimeout(10.0)
        rfile = conn.makefile("r", encoding="utf-8", errors="replace", newline="\n")

        def send(payload: dict) -> None:
            conn.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))

        def read_until(req_id: int) -> tuple[dict, list[dict]]:
            notes: list[dict] = []
            while True:
                line = rfile.readline()
                if not line:
                    raise AssertionError(f"connection closed while waiting for id={req_id}")
                msg = json.loads(line)
                if msg.get("id") == req_id:
                    return msg, notes
                notes.append(msg)

        send({"protocol": "pcw/1", "id": 1, "source": "ai:tcp_check", "payload": {"op": "hello", "client": "tcp-check"}})
        hello, _ = read_until(1)
        assert hello.get("ok") is True and hello["result"]["protocol"] == "pcw/1", f"hello failed: {hello}"
        assert hello["result"]["scenario_loaded"] is True
        send({"protocol": "pcw/1", "id": 2, "source": "ai:tcp_check", "payload": {"op": "command", "command": {"command": "send_input", "entity": 1, "throttle": 1.0}}})
        r2, _ = read_until(2)
        assert r2.get("ok") is True, f"send_input failed: {r2}"
        send({"protocol": "pcw/1", "id": 3, "source": "ai:tcp_check", "payload": {"op": "command", "command": {"command": "step", "ticks": 50}}})
        r3, notes = read_until(3)
        assert r3.get("ok") is True and r3["result"]["tick"] == 50, f"step failed: {r3}"
        send({"protocol": "pcw/1", "id": 4, "source": "ai:tcp_check", "payload": {"op": "query", "query": {"query": "derived", "entity": 1}}})
        r4, notes4 = read_until(4)
        assert r4.get("ok") is True and r4["result"]["altitude_m"] > 5.0, f"expected liftoff over TCP: {r4}"
        assert r4["result"]["landed"] is False
        all_notes = notes + notes4
        assert all_notes, "expected at least one event notification over TCP"
        assert all(n.get("notification") == "event" and n.get("protocol") == "pcw/1" for n in all_notes), f"bad notifications: {all_notes[:2]}"
        kinds = [n.get("event", {}).get("kind") for n in all_notes]
        assert "EngineIgnition" in kinds, f"expected EngineIgnition notification, got {kinds}"
        return "PASS", f"127.0.0.1:{port} TCP：hello → send_input → step 50 → derived（高度 {r4['result']['altitude_m']:.1f} m）；事件通知 {len(all_notes)} 条（{', '.join(kinds)}）"
    finally:
        try:
            if conn is not None:
                conn.close()
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)


def main() -> int:
    ap = argparse.ArgumentParser(description="PCWEngine 人工介入预检")
    ap.add_argument("--root", default=str(SCRIPT_ROOT), help="仓库根目录（默认：脚本所在仓库）")
    ap.add_argument("--exe", default=None, help="pcw-headless 可执行文件路径（默认自动查找/构建）")
    ap.add_argument("--fast", action="store_true", help="跳过 cargo test --workspace（只跑已构建二进制与脚本）")
    ap.add_argument("--out", default="reports", help="报告输出目录（相对仓库根，默认 reports）")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    out_dir = Path(args.out) if Path(args.out).is_absolute() else root / args.out
    exe = find_exe(root, args.exe)
    chk = Checker()
    state: dict[str, Any] = {"report": None}

    print("=" * 78)
    print("PCWEngine 人工介入预检 (human_check.py)")
    print(f"仓库: {root}")
    print(f"时间: {utc_now()}   平台: {platform.platform()}   Python: {sys.version.split()[0]}")
    print("=" * 78)

    def c_env() -> tuple[str, str]:
        if sys.version_info < (3, 9):
            return "FAIL", f"Python {sys.version.split()[0]} < 3.9"
        return "PASS", f"Python {sys.version.split()[0]} ({platform.system()} {platform.machine()})"

    chk.run("H01", "运行环境 Python", c_env)

    def c_git() -> tuple[str, str]:
        code, out, _ = run_cmd(["git", "rev-parse", "--short", "HEAD"], root, 30)
        if code != 0:
            return "FAIL", "git 不可用或不是仓库"
        head = out.strip()
        code2, status, _ = run_cmd(["git", "status", "--porcelain"], root, 30)
        dirty = len([l for l in status.splitlines() if l.strip()])
        state["git"] = f"{head}{' (dirty: %d)' % dirty if dirty else ''}"
        return "PASS", f"HEAD={head} 工作区{'有未提交改动: %d 项' % dirty if dirty else '干净'}"

    chk.run("H02", "Git 仓库状态", c_git)

    def c_build() -> tuple[str, str]:
        nonlocal exe
        lib_ok = find_protocol_lib(root) is not None
        if (not exe.exists()) or (not lib_ok):
            code, out, err = run_cmd(["cargo", "build", "--release", "--workspace"], root, 900)
            if code != 0:
                return "FAIL", f"cargo build --release --workspace 失败 (exit {code}): {(err or out)[-300:]}"
        exe = find_exe(root, args.exe)
        lib = find_protocol_lib(root)
        if not exe.exists():
            return "FAIL", f"缺少可执行文件: {exe}"
        if lib is None:
            return "FAIL", "缺少协议动态库（pcw_protocol.dll / libpcw_protocol.so）"
        state["exe"] = str(exe)
        return "PASS", f"{exe.relative_to(root)}（{exe.stat().st_size // 1024} KiB）；{lib.name}"

    chk.run("H03", "release 构建产物（pcw-headless + pcw_protocol 库）", c_build)
    exe = find_exe(root, args.exe) if find_exe(root, args.exe).exists() else exe

    def c_tests() -> tuple[str, str]:
        if args.fast:
            return "SKIP", "已指定 --fast"
        if shutil.which("cargo") is None:
            return "FAIL", "未找到 cargo；请安装 Rust 工具链或使用 --fast（但人工签核前建议至少跑过一次 cargo test）"
        code, out, err = run_cmd(["cargo", "test", "--workspace", "--message-format", "short"], root, 900)
        if code != 0:
            lines = (out + "\n" + err).splitlines()
            interesting = [
                l.strip()
                for l in lines
                if ("FAILED" in l or "panicked" in l or "assertion" in l or l.strip().startswith("left:")
                    or l.strip().startswith("right:") or l.strip().startswith("---- ") or "test result:" in l)
            ]
            snippet = " | ".join(interesting[-12:]) if interesting else (out + "\n" + err)[-1800:]
            return "FAIL", f"cargo test 失败 (exit {code}): {snippet[:1800]}"
        import re
        passed = sum(int(m) for m in re.findall(r"test result: ok\. (\d+) passed", out))
        failed = sum(int(m[1]) for m in re.findall(r"test result: FAILED\. (\d+) passed; (\d+) failed", out))
        return "PASS", f"全部测试通过：{passed} 项（workspace 单元测试 + 协议/渲染/场景集成测试），失败 {failed}"

    chk.run("H04", "Rust 测试 cargo test --workspace", c_tests)

    def c_verify() -> tuple[str, str]:
        code, out, err = run_cmd([str(exe), "verify", "--out", str(out_dir)], root, 600)
        rp = out_dir / "verification_report.json"
        if not rp.exists():
            return "FAIL", f"verify 未生成报告 (exit {code}): {(out + err)[-400:]}"
        rep = json.loads(rp.read_text(encoding="utf-8"))
        state["report"] = rep
        state["verify_stdout"] = out
        if code != 0:
            return "FAIL", f"verify 退出码 {code}（2=存在未通过基准）; {rep.get('passed_count')}/{rep.get('total_count')}"
        if not (rep.get("passed_all") and rep.get("passed_count") == 8 and rep.get("total_count") == 8):
            return "FAIL", f"{rep.get('passed_count')}/{rep.get('total_count')} 通过"
        ids = sorted(r["id"] for r in rep["results"])
        if ids != list(range(1, 9)):
            return "FAIL", f"基准编号不完整: {ids}"
        return "PASS", f"退出码 0，8/8 项通过（AI 自测）；报告已刷新 {rp.relative_to(root)}"

    chk.run("H05", "验收基准 verify（B1–B8）", c_verify)

    def c_draft() -> tuple[str, str]:
        rep = state.get("report")
        if not rep:
            return "FAIL", "缺少 verification_report.json"
        if rep.get("draft_thresholds") is not True:
            return "FAIL", "draft_thresholds 应为 true（阈值尚未人工签核）"
        bad = [r["code"] for r in rep["results"] if "draft" not in r.get("threshold_status", "") or "pending human sign-off" not in r.get("threshold_status", "")]
        if bad:
            return "FAIL", f"阈值状态未标注草案: {bad}"
        md = out_dir / "verification_report.md"
        if not md.exists():
            return "FAIL", "缺少 verification_report.md"
        text = md.read_text(encoding="utf-8")
        for needle in ("待人工签核", "签核", "B1", "B8"):
            if needle not in text:
                return "FAIL", f"Markdown 报告缺少关键内容: {needle}"
        return "PASS", "JSON draft_thresholds=true；8 项 threshold_status 均为草案；Markdown 含人工签核区"

    chk.run("H06", "阈值草案标注与报告完整性", c_draft)

    def c_export() -> tuple[str, str]:
        code, out, err = run_cmd([str(exe), "export-scenarios", "--out", str(root / "scenarios")], root, 120)
        if code != 0:
            return "FAIL", f"export-scenarios 失败: {(err or out)[-300:]}"
        idx = json.loads((root / "scenarios" / "index.json").read_text(encoding="utf-8"))
        names = idx.get("scenarios", [])
        if len(names) != 10:
            return "FAIL", f"index.json 场景数 {len(names)} != 10"
        for n in names:
            p = root / "scenarios" / f"{n}.json"
            if not p.exists():
                return "FAIL", f"缺少场景文件 {p.name}"
            sc = json.loads(p.read_text(encoding="utf-8"))
            if sc.get("name") != n or "dt_core" not in sc:
                return "FAIL", f"场景文件 {p.name} 内容异常（name={sc.get('name')}）"
        return "PASS", f"10 个场景 JSON 已导出并校验（dt_core 与 name 一致）"

    chk.run("H07", "场景导出 scenarios/*.json", c_export)

    def c_run() -> tuple[str, str]:
        scen = root / "scenarios" / "rocket_assembly_launch.json"
        code, out, err = run_cmd([str(exe), "run", "--scenario", str(scen), "--ticks", "700"], root, 120)
        if code != 0:
            return "FAIL", f"run 失败: {(err or out)[-300:]}"
        s = json.loads(out)
        if s.get("ticks_executed") != 700 or abs(float(s.get("sim_time_s", 0)) - 35.0) > 1e-9:
            return "FAIL", f"run 结果异常: {s}"
        if len(str(s.get("state_hash", ""))) != 16 or not isinstance(s.get("events_total"), int):
            return "FAIL", f"缺少状态哈希/事件计数: {s}"
        return "PASS", f"run 700 tick（35.0 s）完成；scenario.commands 脚本已应用，事件 {s.get('events_total')} 条，state_hash={s.get('state_hash')}，耗时 {s.get('wall_seconds', 0)*1000:.2f} ms"

    chk.run("H08", "无头运行 run（含 scenario.commands 脚本输入）", c_run)

    def c_record_replay() -> tuple[str, str]:
        scen = root / "scenarios" / "rocket_assembly_launch.json"
        with tempfile.TemporaryDirectory(prefix="pcw_human_check_") as td:
            rec_path = Path(td) / "recording.json"
            code, out, err = run_cmd([str(exe), "record", "--scenario", str(scen), "--ticks", "700", "--out", str(rec_path), "--quiet"], root, 120)
            if code != 0 or not rec_path.exists():
                return "FAIL", f"record 失败: {(err or out)[-300:]}"
            rec = json.loads(rec_path.read_text(encoding="utf-8"))
            if rec.get("format") != "PCWRecording/1" or rec.get("total_ticks") != 700:
                return "FAIL", f"录制文件异常: format={rec.get('format')} total_ticks={rec.get('total_ticks')}"
            n_cmds = len(rec.get("commands", []))
            if n_cmds < 2:
                return "FAIL", f"脚本输入未写入录制（commands={n_cmds}，期望 ≥2：tick0 与 tick600）"
            code, out, err = run_cmd([str(exe), "replay", str(rec_path)], root, 120)
            if code != 0:
                return "FAIL", f"replay 退出码 {code}: {(err or out)[-300:]}"
            rep = json.loads(out)
            if not rep.get("ok") or rep.get("mismatches"):
                return "FAIL", f"回放不一致: {rep.get('mismatches')}"
            if rep.get("ticks_replayed") != 700 or rep.get("commands_applied", 0) < n_cmds:
                return "FAIL", f"回放统计异常: {rep}"
            return "PASS", f"录制 commands={n_cmds}、checkpoints={len(rec.get('checkpoints', []))}；回放 {rep['ticks_replayed']} tick、比对 {rep['checkpoints_compared']} 检查点、mismatch=0"

    chk.run("H09", "录制 record / 回放 replay 一致性", c_record_replay)

    def c_serve_script() -> tuple[str, str]:
        scen = root / "scenarios" / "rocket_assembly_launch.json"
        demo = root / "examples" / "serve_demo.jsonl"
        code, out, err = run_cmd([str(exe), "serve", "--scenario", str(scen), "--script", str(demo)], root, 120)
        if code != 0:
            return "FAIL", f"serve --script 失败: {err[-300:]}"
        msgs = [json.loads(l) for l in out.splitlines() if l.strip()]
        responses = {m["id"]: m for m in msgs if "id" in m}
        notes = [m for m in msgs if m.get("notification") == "event"]
        expect_ok = {1, 2, 3, 4, 5, 7, 8, 9, 10, 11}
        missing = [i for i in expect_ok if not responses.get(i, {}).get("ok")]
        if missing:
            return "FAIL", f"这些请求未成功: {missing}"
        if responses[6].get("ok") is not False or responses[6]["error"]["code"] != "permission_denied":
            return "FAIL", f"id 6 应为 permission_denied: {responses.get(6)}"
        if responses[12].get("ok") is not False or responses[12]["error"]["code"] != "unsupported_operation":
            return "FAIL", f"id 12 应为 unsupported_operation: {responses.get(12)}"
        if responses[13].get("ok") is not False or responses[13]["error"]["code"] != "incompatible_protocol_version":
            return "FAIL", f"id 13 应为 incompatible_protocol_version: {responses.get(13)}"
        if not notes or any(n.get("protocol") != "pcw/1" for n in notes):
            return "FAIL", "缺少事件通知或通知协议名异常"
        return "PASS", f"13 个请求响应符合预期（10 成功 / 权限拒绝 / 未知操作 / 协议不兼容），另有 {len(notes)} 条事件通知"

    chk.run("H10", "协议演示 serve --script examples/serve_demo.jsonl", c_serve_script)

    def c_client_flow() -> tuple[str, str]:
        scen = root / "scenarios" / "rocket_assembly_launch.json"
        with EngineClient(exe, scenario=scen, source="ai:human_check") as client:
            hello = client.hello("human-check")
            assert hello["protocol"] == "pcw/1" and hello["scenario"] == "rocket_assembly_launch"
            assert hello["permissions"] == ["read_only", "control"], hello["permissions"]
            client.command({"command": "send_input", "entity": 1, "throttle": 1.0})
            st = client.step(100)
            assert st["tick"] == 100
            d = client.query({"query": "derived", "entity": 1})
            assert d["altitude_m"] > 50.0 and d["landed"] is False, f"未起飞: {d.get('altitude_m')} / {d.get('landed')}"
            try:
                client.command({"command": "set_state", "entity": 1, "mass": 800.0})
                raise AssertionError("set_state 不应在无授权时成功")
            except ProtocolError as e:
                assert e.code == "permission_denied", e.code
            try:
                client.command({"command": "grant_permission", "permission": "state_modify", "grant": True})
                raise AssertionError("AI 不应能自行授权")
            except ProtocolError as e:
                assert e.code == "permission_denied", e.code
            g = client.command({"command": "grant_permission", "permission": "state_modify", "grant": True, "reason": "human_check"}, source="human:human_check")
            assert "state_modify" in g["permissions"]
            r = client.command({"command": "set_state", "entity": 1, "mass": 800.0})
            assert abs(r["mass"] - 800.0) < 1e-9
            audit = client.query({"query": "audit", "limit": 100})
            entries = audit["entries"]
            assert any(e["allowed"] is False and e["action"] == "set_state" for e in entries)
            assert any(e["allowed"] is False and e["source"] == "ai:human_check" and e["action"] == "grant_permission" for e in entries)
            assert any(e["allowed"] is True and e["source"] == "human:human_check" for e in entries)
            assert any(e["allowed"] is True and e["action"] == "set_state" for e in entries)
            alt = f"{d['altitude_m']:.1f}"
        return "PASS", f"握手/权限默认拒绝/AI 自授权被拒/human 授权/改状态/审计全部符合预期；100 tick 后高度 {alt} m"

    chk.run("H11", "协议客户端交互 + 人工授权 + 审计（pcwtools.EngineClient）", c_client_flow)

    def c_cabi() -> tuple[str, str]:
        lib = find_protocol_lib(root)
        if lib is None:
            return "FAIL", "未找到协议动态库"
        return c_abi_check(lib, root)

    chk.run("H12", "C ABI 实际加载调用（ctypes）", c_cabi)

    def c_repl() -> tuple[str, str]:
        return repl_smoke(exe, root)

    chk.run("H13", "交互式 REPL 冒烟（python -m pcwtools repl）", c_repl)

    def c_tcp() -> tuple[str, str]:
        return tcp_smoke(exe, root)

    chk.run("H14", "serve --tcp 真实 TCP 套接字协议往返", c_tcp)

    # ------------------------------------------------------------------ reports
    counts = chk.counts
    failed = counts.get("FAIL", 0)
    report = state.get("report")
    git_label = state.get("git", "unknown")
    out_dir.mkdir(parents=True, exist_ok=True)

    md: list[str] = []
    md.append("# PCWEngine 人工介入预检报告（human_check.py）\n")
    md.append(f"- 生成时间：{utc_now()}")
    md.append(f"- 平台：{platform.platform()}；Python {sys.version.split()[0]}")
    md.append(f"- 仓库提交：{git_label}")
    md.append(f"- 预检结论：**{'READY — 可进入人工测试/签核' if failed == 0 else 'NOT READY — 存在失败项'}**")
    md.append(f"- 检查项汇总：PASS {counts.get('PASS', 0)} / FAIL {failed} / SKIP {counts.get('SKIP', 0)}\n")
    md.append("## 自动化检查清单\n")
    md.append("| 编号 | 检查项 | 状态 | 耗时(ms) | 说明 |")
    md.append("|------|--------|------|----------|------|")
    for r in chk.rows:
        detail = r["detail"].replace("|", "\\|").replace("\n", " ")
        md.append(f"| {r['id']} | {r['name']} | {r['status']} | {r['duration_ms']} | {detail} |")
    md.append("")
    if report:
        md.append("## 自主验收指标快照（AI 自测；阈值均为草案，待人工签核）\n")
        md.append("| 项 | 基准 | 指标 | 实测 | 单位 | 草案判定 | AI 自测 |")
        md.append("|----|------|------|------|------|----------|---------|")
        for r in report.get("results", []):
            v = r.get("value")
            if isinstance(v, (int, float)) and v != 0 and (abs(v) < 1e-3 or abs(v) >= 1e6):
                vs = f"{v:.4e}"
            elif isinstance(v, (int, float)):
                vs = f"{v:.6f}"
            else:
                vs = str(v)
            md.append(f"| {r['code']} | {r['name']} | `{r['metric']}` | {vs} | {r['unit']} | {r['comparator']} {r['threshold']} | {'PASS' if r['passed'] else 'FAIL'} |")
        md.append("")
        md.append(f"- 报告文件：`reports/verification_report.md`、`reports/verification_report.json`（生成于 {report.get('generated_utc')}）")
        md.append(f"- 通过项：{report.get('passed_count')}/{report.get('total_count')}；`draft_thresholds={report.get('draft_thresholds')}`\n")
    md.append("## 下一步（人工介入）\n")
    md.append("1. 阅读 `HUMAN_TEST_GUIDE.md`（人工测试介入指南）并逐项体验交互式 REPL。")
    md.append("2. 阅读 `reports/verification_report.md`，逐项核对 B1–B8 的阈值与度量口径；有修订意见时写入 `12_OpenItems.md` 决策记录。")
    md.append("3. 如需记录签核：复制 `reports/human_signoff_template.md` 为 `reports/human_signoff.md`，填写后提交。")
    md.append("4. 渲染/表现层（07）、多人网络传输（08）、FFRE/人数上限等开放项仍需人工决策（见 `12_OpenItems.md`）。")
    md.append("")
    if failed:
        md.append("## 失败项\n")
        for r in chk.rows:
            if r["status"] == "FAIL":
                md.append(f"- **{r['id']} {r['name']}**：{r['detail']}")
        md.append("")
    report_path = out_dir / "human_check_report.md"
    report_path.write_text("\n".join(md) + "\n", encoding="utf-8")

    # Sign-off template (never overwrite an existing human-written sign-off).
    tmpl = out_dir / "human_signoff_template.md"
    t: list[str] = []
    t.append("# PCWEngine 人工验收签核单（模板）\n")
    t.append("> 本文件由 `scripts/human_check.py` 生成。请复制为 `reports/human_signoff.md` 后填写并提交；不要直接修改模板。\n")
    t.append(f"- 预检生成时间：{utc_now()}")
    t.append(f"- 仓库提交：{git_label}")
    t.append(f"- 自动化预检结果：PASS {counts.get('PASS', 0)} / FAIL {failed} / SKIP {counts.get('SKIP', 0)}（详见 `reports/human_check_report.md`）")
    if report:
        t.append(f"- 验收基准：{report.get('passed_count')}/{report.get('total_count')} AI 自测通过（阈值全部为草案）\n")
    t.append("## 人工检查项\n")
    t.append("- [ ] 已复跑 `python scripts\\human_check.py`（非 `--fast`）并查看输出与 `reports/human_check_report.md`")
    t.append("- [ ] 已阅读 `reports/verification_report.md`，确认 B1–B8 的阈值数值与度量口径")
    t.append("  - [ ] B1（<1% 轨道半径）是否改为更严格阈值（例如 km 级）")
    t.append("  - [ ] B2（<5% 落点偏差）是否保持；是否接受参考解复用核心 DOPRI5 的残余风险（建议用独立工具复核一次）")
    t.append("  - [ ] B4 新增连续性阈值 ≤1e-5 m / ≤1e-9 m/s 是否认可")
    t.append("  - [ ] B8 峰值工作集度量口径（整验证进程、GetProcessMemoryInfo）是否认可")
    t.append("- [ ] 已按 `HUMAN_TEST_GUIDE.md` 完成 REPL 人工体验：默认拒绝 → human 授权 → set_state → audit；record → replay")
    t.append("- [ ] 已确认渲染层边界：`pcw-render-host` 仅为只读占位（07 由人工主攻）")
    t.append("- [ ] 已审阅 `12_OpenItems.md` 的开放项与决策记录，明确后续处置\n")
    t.append("## 签核结论\n")
    t.append("- [ ] 通过——阈值按 10 文档草案生效")
    t.append("- [ ] 通过——但阈值/口径有修订（修订内容已写入 `12_OpenItems.md` 决策记录）")
    t.append("- [ ] 暂缓 / 不通过（原因：______________________________）\n")
    t.append("签核人：________________    日期：________________    备注：________________________________\n")
    tmpl.write_text("\n".join(t) + "\n", encoding="utf-8")

    print("-" * 78)
    print(f"汇总: PASS {counts.get('PASS', 0)} / FAIL {failed} / SKIP {counts.get('SKIP', 0)}")
    print(f"报告: {report_path}")
    print(f"签核模板: {tmpl}（复制为 human_signoff.md 后填写）")
    if failed == 0:
        print("结论: READY — 人工可介入测试与签核。建议下一步：运行 python -m pcwtools repl 体验交互控制台，并阅读 HUMAN_TEST_GUIDE.md。")
        print("提醒: 所有阈值仍为草案，最终通过标准需人工签核（见 10_Verification.md）。")
        return 0
    print("结论: NOT READY — 请先查看上面 [FAIL] 项。")
    return 1


if __name__ == "__main__":
    sys.exit(main())