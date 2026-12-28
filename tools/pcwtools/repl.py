"""Interactive human console (REPL) for PCWEngine over the pcw/1 stdio protocol.

The REPL is a thin client: it spawns ``pcw-headless serve`` and sends protocol requests,
so it exercises exactly the same command/query/audit paths an AI or external tool would use.
Type ``help`` inside the REPL for the command list.
"""

from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path
from typing import Any, Optional

from .protocol import EngineClient, ProtocolError, PROTOCOL_VERSION

HELP = """\
命令（默认来源 ai:agent；grant/revoke 使用 human:repl）：

  观察
    hello                     握手：协议版本、场景、当前权限、能力数量
    status                    关键遥测（tick / 坐标时 / 实体数 / 事件数 / 步长状态）
    telemetry                 完整遥测 JSON
    state [entity]            状态：指定实体输出完整 JSON；不带参数输出摘要
    derived <entity>          派生量（轨道根数 / 速度 / 高度 / 气动诊断等）
    events [N | all] [kind=K] 事件列表：默认显示最近 N 条摘要（N=10），all 输出完整 JSON
    audit [N]                 审计日志（最近 N 条，默认 20）
    permissions               当前已授权限
    capabilities              已加载域模型与能力
    models                    内置/已加载模型元数据摘要
    snapshot [full|delta]     拉取快照（delta 会推进增量基线）
    notifications [N]         查看已接收的事件通知（最近 N 条摘要）

  控制（control 权限，默认已授）
    step [N]  / run N         推进 N 个核心固定 tick（默认 1）
    input <e> throttle=0.5 pitch=0.1 yaw=0 roll=0
    throttle <e> <0..1>       快捷设置节流阀
    record start [interval] [label]
    record stop [file]        停止录制；给出 file 时把 PCWRecording/1 保存为 JSON
    replay <file>             回放录制文件（需要 state_modify，先 grant state_modify）

  状态修改 / 授权 / 配置（需人工授权）
    grant <state_modify|config>     以 human:repl 身份授权
    revoke <state_modify|config>    以 human:repl 身份收回
    set_state <e> mass=1200 pos=0,0,0 vel=0,100,0 attitude=1,0,0,0 ang_vel=0,0,0.1
    configure dt_core=0.05 evolve  （仅 tick 0 且需 config）

  其他
    raw <json>                直接发送一行原始协议 JSON
    scenarios                 列出 scenarios/ 目录下可加载的场景
    help / ?                  本帮助
    quit / exit               退出
"""


def _split_args(line: str) -> list[str]:
    """Split a REPL line while preserving Windows backslashes in paths.

    ``shlex.split(posix=True)`` treats backslashes as escapes (breaking ``C:\\path\\file``);
    posix=False keeps backslashes but keeps surrounding quotes, so strip matching outer quotes.
    """
    try:
        parts = shlex.split(line, posix=False)
    except ValueError:
        parts = line.split()
    out: list[str] = []
    for p in parts:
        if len(p) >= 2 and p[0] == p[-1] and p[0] in ("'", '"'):
            p = p[1:-1]
        out.append(p)
    return out


def _pretty(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _triple(text: str) -> dict:
    parts = [float(x) for x in text.replace("(", "").replace(")", "").split(",")]
    if len(parts) != 3:
        raise ValueError("需要 3 个逗号分隔的数值，例如 0,100,0")
    return {"x": parts[0], "y": parts[1], "z": parts[2]}


def _quad(text: str) -> dict:
    parts = [float(x) for x in text.replace("(", "").replace(")", "").split(",")]
    if len(parts) != 4:
        raise ValueError("需要 4 个逗号分隔的数值 w,x,y,z，例如 1,0,0,0")
    return {"w": parts[0], "x": parts[1], "y": parts[2], "z": parts[3]}


def _summarize_event(ev: dict) -> str:
    ent = ev.get("entity")
    ent_s = "-" if ent is None else str(ent)
    msg = (ev.get("message") or "").strip()
    if len(msg) > 70:
        msg = msg[:67] + "..."
    return f"#{ev.get('id')} tick={ev.get('tick')} kind={ev.get('kind')} entity={ent_s} msg={msg}"


class Repl:
    def __init__(self, client: EngineClient, root: Path, scenario: Optional[Path]):
        self.client = client
        self.root = root
        self.scenario = scenario
        self.quit = False

    # ------------------------------------------------------------------ helpers
    def _notifications(self, print_summary: bool = True) -> None:
        got = self.client.drain_notifications()
        if got and print_summary:
            print(f"  [事件通知 {len(got)} 条]")
            for n in got[:6]:
                print("   ", _summarize_event(n.get("event", {})))
            if len(got) > 6:
                print(f"    ... 其余 {len(got) - 6} 条略（可用 notifications 或 events 查看）")

    def _cmd(self, command: dict, source: str = "ai:agent") -> Any:
        res = self.client.command(command, source=source)
        self._notifications()
        return res

    def _query(self, query: dict) -> Any:
        return self.client.query(query)

    def _do_set_state(self, argv: list[str]) -> None:
        if len(argv) < 3:
            raise ValueError("用法: set_state <entity> field=value [field=value ...]")
        entity = int(argv[1])
        cmd: dict[str, Any] = {"command": "set_state", "entity": entity}
        for tok in argv[2:]:
            if "=" not in tok:
                raise ValueError(f"参数需要 field=value 形式: {tok}")
            key, raw = tok.split("=", 1)
            if key == "mass":
                cmd["mass"] = float(raw)
            elif key in ("pos", "vel", "ang_vel"):
                cmd[key] = _triple(raw)
            elif key == "attitude":
                cmd["attitude"] = _quad(raw)
            else:
                raise ValueError(f"不支持的字段 '{key}'（支持 mass, pos, vel, attitude, ang_vel）")
        res = self._cmd(cmd)
        print(f"  set_state 成功: 实体 {res.get('entity')} 当前质量 {res.get('mass')} kg")

    def _do_record(self, argv: list[str]) -> None:
        if len(argv) < 2:
            raise ValueError("用法: record start [interval] [label] | record stop [file] | record show")
        sub = argv[1]
        if sub == "start":
            interval = int(argv[2]) if len(argv) >= 3 and argv[2].isdigit() else 1
            label = argv[3] if len(argv) >= 4 else (argv[2] if len(argv) >= 3 and not argv[2].isdigit() else "repl")
            res = self._cmd({"command": "record_start", "label": label, "checkpoint_interval": interval})
            print(f"  录制已开始: checkpoint_interval={res.get('checkpoint_interval')}（仅 tick 0 可开始）")
        elif sub == "stop":
            res = self._cmd({"command": "record_stop"})
            print("  录制已停止:")
            _pretty(res)
            if len(argv) >= 3:
                out = Path(argv[2])
                if not out.is_absolute():
                    out = Path.cwd() / out
                rec = self._query({"query": "recording"})
                if not isinstance(rec, dict) or "format" not in rec:
                    print("  [警告] 未能从引擎取回录制内容，未保存文件")
                    return
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
                print(f"  已保存录制文件: {out}（{rec.get('total_ticks')} ticks, {len(rec.get('checkpoints', []))} checkpoints, {len(rec.get('commands', []))} commands）")
        elif sub == "show":
            rec = self._query({"query": "recording"})
            if isinstance(rec, dict) and "format" in rec:
                print(f"  format={rec.get('format')} label={rec.get('label')} total_ticks={rec.get('total_ticks')} commands={len(rec.get('commands', []))} checkpoints={len(rec.get('checkpoints', []))} ended={rec.get('ended')}")
                for c in rec.get("commands", [])[:20]:
                    print(f"    tick={c.get('tick')} source={c.get('source')} command={json.dumps(c.get('command'), ensure_ascii=False)[:100]}")
            else:
                print("  当前没有录制")
        else:
            raise ValueError("用法: record start [interval] [label] | record stop [file] | record show")

    # ------------------------------------------------------------------ dispatch
    def handle(self, line: str) -> bool:
        argv = _split_args(line)
        if not argv:
            return True
        cmd = argv[0].lower()
        try:
            if cmd in ("quit", "exit", "q"):
                self.quit = True
                return False
            if cmd in ("help", "?", "h"):
                print(HELP)
            elif cmd == "hello":
                res = self.client.hello("human-repl")
                _pretty({
                    "protocol": res.get("protocol"),
                    "protocol_version": res.get("protocol_version"),
                    "core_version": res.get("core_version"),
                    "scenario": res.get("scenario"),
                    "scenario_loaded": res.get("scenario_loaded"),
                    "permissions": res.get("permissions"),
                    "capabilities_count": len(res.get("capabilities", [])),
                    "compatibility_policy": res.get("compatibility_policy"),
                })
            elif cmd == "status":
                t = self._query({"query": "telemetry"})
                keys = ["tick", "coord_time_s", "dt_core_s", "entity_count", "event_count", "paused", "time_scale", "requested_time_scale", "effective_time_scale", "dropped_ticks", "budget_overruns", "state_hash", "events_hash"]
                summary = {k: t[k] for k in keys if k in t}
                _pretty(summary if summary else t)
            elif cmd in ("telemetry", "time"):
                _pretty(self._query({"query": "telemetry"}))
            elif cmd == "state":
                if len(argv) >= 2:
                    _pretty(self._query({"query": "state", "entity": int(argv[1])}))
                else:
                    st = self._query({"query": "state"})
                    print(f"  tick={st.get('tick')} coord_time_s={st.get('coord_time_s')} entities={len(st.get('entities', []))}")
                    for e in st.get("entities", []):
                        b = e.get("body", {})
                        pos = b.get("pos") or e.get("pos", {})
                        print(f"    id={e.get('id')} name={e.get('name')} kind={e.get('kind')} frame={e.get('frame')} mass={b.get('mass')} pos=({pos.get('x', 0):.3f},{pos.get('y', 0):.3f},{pos.get('z', 0):.3f})")
                    print("  提示：state <entity> 可查看完整 JSON")
            elif cmd == "derived":
                if len(argv) < 2:
                    raise ValueError("用法: derived <entity>")
                _pretty(self._query({"query": "derived", "entity": int(argv[1])}))
            elif cmd == "events":
                q: dict[str, Any] = {"query": "events"}
                want_n = 10
                show_all = False
                for tok in argv[1:]:
                    if tok == "all":
                        show_all = True
                    elif tok.startswith("kind="):
                        q["kind"] = tok.split("=", 1)[1]
                    elif tok.isdigit():
                        want_n = int(tok)
                    else:
                        raise ValueError(f"无法识别的参数: {tok}（用法: events [N|all] [kind=K]）")
                res = self._query(q)
                evs = res.get("events", [])
                if show_all:
                    _pretty(res)
                else:
                    print(f"  事件总数: {res.get('count', len(evs))}（显示最近 {min(want_n, len(evs))} 条）")
                    for ev in evs[-want_n:]:
                        print("   ", _summarize_event(ev))
            elif cmd == "audit":
                limit = int(argv[1]) if len(argv) >= 2 else 20
                res = self._query({"query": "audit", "limit": limit})
                print(f"  审计总条数: {res.get('total_entries')}（显示最近 {len(res.get('entries', []))} 条）")
                for e in res.get("entries", []):
                    detail = e.get("detail") or ""
                    if len(detail) > 64:
                        detail = detail[:61] + "..."
                    print(f"    seq={e.get('seq')} tick={e.get('tick')} source={e.get('source')} action={e.get('action')} perm={e.get('permission')} allowed={e.get('allowed')} {detail}")
            elif cmd == "permissions":
                _pretty(self._query({"query": "permissions"}))
            elif cmd == "capabilities":
                _pretty(self._query({"query": "capabilities"}))
            elif cmd == "models":
                res = self._query({"query": "models"})
                loaded = res.get("loaded", [])
                builtin = res.get("builtin", [])
                print(f"  已加载 {len(loaded)} 个域模型:")
                for m in loaded:
                    print(f"    loaded: {m.get('id')} — {m.get('name')} (precision={m.get('precision')})")
                print(f"  内置模型元数据 {len(builtin)} 个:")
                for m in builtin:
                    print(f"    builtin: {m.get('id')} — {m.get('name')} (precision={m.get('precision')}, refs={m.get('verification_refs')})")
            elif cmd == "snapshot":
                kind = argv[1] if len(argv) >= 2 else "full"
                snap = self._query({"query": "snapshot", "kind": kind})
                summary = {"kind": kind, "keys": list(snap.keys())}
                if "entities" in snap:
                    summary["entities"] = len(snap["entities"])
                if "upsert" in snap:
                    summary["upsert"] = len(snap["upsert"])
                    summary["removed"] = len(snap.get("removed", []))
                summary["tick"] = snap.get("tick")
                summary["coord_time"] = snap.get("coord_time")
                _pretty(summary)
            elif cmd == "notifications":
                n = int(argv[1]) if len(argv) >= 2 else 5
                print(f"  已接收事件通知共 {len(self.client.notifications)} 条（最近 {min(n, len(self.client.notifications))} 条）")
                for note in self.client.notifications[-n:]:
                    print("   ", _summarize_event(note.get("event", {})))
            elif cmd in ("step", "run"):
                ticks = int(argv[1]) if len(argv) >= 2 else 1
                res = self._cmd({"command": "step", "ticks": ticks})
                print(f"  已推进 {res.get('ticks_advanced', ticks)} tick -> tick={res.get('tick')} coord_time_s={res.get('coord_time_s')} state_hash={res.get('state_hash')}")
            elif cmd == "throttle":
                if len(argv) < 3:
                    raise ValueError("用法: throttle <entity> <0..1>")
                res = self._cmd({"command": "send_input", "entity": int(argv[1]), "throttle": float(argv[2])})
                print(f"  输入已设置: entity={res.get('entity')} control={res.get('control')}")
            elif cmd == "input":
                if len(argv) < 3:
                    raise ValueError("用法: input <entity> throttle=0.5 pitch=0.1 yaw=0 roll=0")
                entity = int(argv[1])
                cmd_obj: dict[str, Any] = {"command": "send_input", "entity": entity}
                for tok in argv[2:]:
                    if "=" not in tok:
                        raise ValueError(f"参数需要 field=value 形式: {tok}")
                    k, v = tok.split("=", 1)
                    if k not in ("throttle", "pitch", "yaw", "roll"):
                        raise ValueError(f"不支持的控制量 '{k}'（throttle, pitch, yaw, roll）")
                    cmd_obj[k] = float(v)
                res = self._cmd(cmd_obj)
                print(f"  输入已设置: entity={res.get('entity')} control={res.get('control')}")
            elif cmd == "set_state":
                self._do_set_state(argv)
            elif cmd in ("grant", "revoke"):
                if len(argv) < 2:
                    raise ValueError(f"用法: {cmd} <state_modify|config>")
                perm = argv[1]
                on = cmd == "grant"
                res = self._cmd(
                    {"command": "grant_permission", "permission": perm, "grant": on, "reason": "human repl"},
                    source="human:repl",
                )
                print(f"  权限已更新（来源 human:repl）: granted={res.get('permissions')}")
            elif cmd == "configure":
                if len(argv) < 2:
                    raise ValueError("用法: configure dt_core=0.05 [evolve]")
                cmd_obj = {"command": "configure"}
                for tok in argv[1:]:
                    if tok == "evolve":
                        cmd_obj.setdefault("domains", {})["thermal"] = {"evolve": True}
                    elif tok.startswith("dt_core="):
                        cmd_obj["dt_core"] = float(tok.split("=", 1)[1])
                    else:
                        raise ValueError(f"无法识别的参数: {tok}（支持 dt_core=... / evolve；仅 tick 0 且需 config）")
                res = self._cmd(cmd_obj)
                _pretty(res)
            elif cmd == "record":
                self._do_record(argv)
            elif cmd == "replay":
                if len(argv) < 2:
                    raise ValueError("用法: replay <recording.json>（需要 state_modify，先 grant state_modify）")
                path = Path(argv[1])
                if not path.is_absolute():
                    path = Path.cwd() / path
                rec = json.loads(path.read_text(encoding="utf-8"))
                res = self._cmd({"command": "replay", "recording": rec})
                _pretty(res)
            elif cmd == "raw":
                raw = line.strip()[3:].strip()
                if not raw:
                    raise ValueError("用法: raw {\"protocol\":\"pcw/1\",...}")
                resp = self.client.send_raw(raw)
                _pretty(resp)
                self._notifications()
            elif cmd == "scenarios":
                dirs = [self.root / "scenarios", Path.cwd() / "scenarios"]
                seen: set[str] = set()
                found = False
                for d in dirs:
                    if d.is_dir():
                        for p in sorted(d.glob("*.json")):
                            if p.name == "index.json" or p.name in seen:
                                continue
                            seen.add(p.name)
                            found = True
                            try:
                                sc = json.loads(p.read_text(encoding="utf-8"))
                                print(f"  {p.name}: {sc.get('name')} — {sc.get('description', '')}")
                            except Exception:
                                print(f"  {p.name}")
                if not found:
                    print("  未找到 scenarios/*.json（先运行 pcw-headless export-scenarios）")
            else:
                print(f"未知命令 '{cmd}'，输入 help 查看命令列表")
        except ProtocolError as e:
            print(f"[协议错误] {e.code}: {e}")
            if e.hint:
                print(f"    提示: {e.hint}")
            self._notifications()
        except ValueError as e:
            print(f"[输入错误] {e}")
        except OSError as e:
            print(f"[文件/IO 错误] {e}")
        return True


def run_repl(exe: str | Path, scenario: Optional[str | Path] = None, root: Optional[str | Path] = None) -> int:
    root_path = Path(root).resolve() if root else Path.cwd()
    scen_path: Optional[Path] = Path(scenario) if scenario else None
    if scen_path is not None and not scen_path.is_absolute():
        cand = Path.cwd() / scen_path
        if not cand.exists():
            cand = root_path / scen_path
        scen_path = cand
    with EngineClient(exe, scenario=scen_path, source="ai:agent") as client:
        repl = Repl(client, root_path, scen_path)
        print("PCWEngine 人工交互控制台（pcw/1 over stdio）")
        print(f"引擎: {exe}")
        print(f"场景: {scen_path if scen_path else '(引擎内置默认场景)'}")
        print(f"协议: {PROTOCOL_VERSION}；默认 AI 权限 read_only+control（state_modify/config 需用 grant 以 human:repl 授权）")
        print("输入 help 查看命令，quit 退出。\n")
        try:
            hello = client.hello("human-repl")
            print(f"会话就绪: protocol={hello.get('protocol')} v{hello.get('protocol_version')} scenario={hello.get('scenario')} permissions={hello.get('permissions')}\n")
        except ProtocolError as e:
            print(f"[警告] 握手失败: {e}")
        while True:
            try:
                line = input("pcw> ")
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not repl.handle(line.strip()):
                break
        print("已退出人工控制台。")
    return 0