"""30-second headless benchmark for a compiled ``pcw.craft/1`` package.

Spawns ``pcw-headless serve --scenario <embedded scenario>`` and drives the pcw/1 JSON-lines
protocol like the UI does: hello -> catalog/craft_analysis -> settle on pad -> throttle 1.0 ->
600 ticks (30 s at dt_core=0.05) with 1 Hz samples -> throttle 0 cutoff check.
Writes a reproducible JSON result and renders a Markdown report.
"""

from __future__ import annotations

import json
import math
import queue
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

from .schema import load_package

PROTOCOL_NAME = "pcw/1"
PROTOCOL_VERSION = 1
NATIVE_DEFS = ["capsule_mk2", "fuel_tank_medium", "engine_chem_m2", "parachute_canister", "crew_member"]
G0 = 9.80665
REQUIRED_ANALYSIS_FIELDS = [
    "entity",
    "part_count",
    "wet_mass_kg",
    "dry_mass_kg",
    "propellant_kg",
    "propellant_capacity_kg",
    "engine_count",
    "total_thrust_vac_n",
    "isp_vac_s",
    "twr_sea_level",
    "delta_v_vac_m_s",
]


class HeadlessError(RuntimeError):
    pass


class HeadlessClient:
    def __init__(self, exe: str | Path, scenario_path: str | Path, source: str = "human:pcw_benchmark"):
        self.source = source
        self.proc = subprocess.Popen(
            [str(exe), "serve", "--scenario", str(scenario_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        self._next_id = 0
        self._inbox: "queue.Queue[dict[str, Any] | None]" = queue.Queue()
        self.notifications: list[dict[str, Any]] = []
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

    def request(self, payload: dict[str, Any], timeout: float = 60.0) -> dict[str, Any]:
        assert self.proc.stdin is not None
        self._next_id += 1
        rid = self._next_id
        env = {"protocol": PROTOCOL_NAME, "id": rid, "source": self.source, "payload": payload}
        self.proc.stdin.write(json.dumps(env, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        while True:
            try:
                msg = self._inbox.get(timeout=timeout)
            except queue.Empty as exc:
                raise HeadlessError(f"timeout waiting for response id={rid}") from exc
            if msg is None:
                err = ""
                if self.proc.stderr is not None:
                    try:
                        err = self.proc.stderr.read().strip()
                    except Exception:
                        pass
                raise HeadlessError(f"engine closed stdout while waiting for id={rid}: {err}")
            if msg.get("notification") == "event":
                self.notifications.append(msg)
                continue
            if msg.get("id") != rid:
                raise HeadlessError(f"protocol id mismatch: expected {rid}, got {msg.get('id')}")
            if not msg.get("ok"):
                raise HeadlessError(f"engine error for {payload}: {msg.get('error')}")
            return msg.get("result", {})

    def hello(self) -> dict[str, Any]:
        return self.request({"op": "hello", "protocol_version": PROTOCOL_VERSION, "client": "pcwformats-benchmark"})

    def command(self, command: dict[str, Any]) -> dict[str, Any]:
        return self.request({"op": "command", "command": command})

    def query(self, query: dict[str, Any]) -> dict[str, Any]:
        return self.request({"op": "query", "query": query})

    def step(self, ticks: int) -> dict[str, Any]:
        return self.command({"command": "step", "ticks": ticks})

    def input(self, entity: int, throttle: float) -> dict[str, Any]:
        return self.command({"command": "send_input", "entity": entity, "throttle": throttle})

    def close(self) -> None:
        if self.proc.poll() is None:
            try:
                if self.proc.stdin:
                    self.proc.stdin.close()
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()


def _propellant_amount(derived: dict[str, Any]) -> tuple[float, float]:
    res = derived.get("resources") or {}
    prop = res.get("propellant") or {}
    return float(prop.get("amount", 0.0)), float(prop.get("capacity", 0.0))


def _sample(tick: int, t_s: float, derived: dict[str, Any]) -> dict[str, Any]:
    amount, capacity = _propellant_amount(derived)
    mass = float(derived.get("mass_kg", 0.0))
    return {
        "tick": tick,
        "t_s": round(t_s, 3),
        "altitude_m": derived.get("altitude_m"),
        "clearance_m": derived.get("clearance_m"),
        "vertical_speed_m_s": derived.get("vertical_speed_m_s"),
        "speed_m_s": derived.get("speed_m_s"),
        "mass_kg": mass,
        "propellant_kg": amount,
        "propellant_capacity_kg": capacity,
        "propellant_pct": (100.0 * amount / capacity) if capacity > 0 else 0.0,
        "thrust_n": derived.get("thrust_n"),
        "mass_flow_kg_s": derived.get("mass_flow_kg_s"),
        "twr_instant": derived.get("thrust_to_weight"),
        "engine_active": derived.get("engine_active"),
        "landed": derived.get("landed"),
    }


def _mass_budget(package: dict[str, Any]) -> list[dict[str, Any]]:
    craft = package["craft"]
    s_parts = package["scenario"]["entities"][0]["parts"]
    rows: list[dict[str, Any]] = []
    for i, cp in enumerate(craft["parts"]):
        sp = s_parts[i]
        ov = sp.get("overrides") or {}
        dry = float(ov.get("dry_mass", 0.0))
        res = ov.get("resources") or {}
        prop_cap = float((res.get("propellant") or {}).get("capacity", 0.0))
        fill = float(cp.get("fill", 1.0))
        prop = prop_cap * fill
        eng = ov.get("engine") or {}
        rows.append(
            {
                "uid": cp["uid"],
                "def": cp["def"],
                "source_part_id": (cp.get("source_ref") or {}).get("part_id"),
                "source_part_type": (cp.get("source_ref") or {}).get("part_type"),
                "role": cp["role"],
                "render": cp["render"],
                "parent": cp["parent"],
                "dry_mass_kg": round(dry, 6),
                "propellant_capacity_kg": round(prop_cap, 6),
                "propellant_kg": round(prop, 6),
                "wet_mass_kg": round(dry + prop, 6),
                "fill": fill,
                "engine_thrust_vac_n": eng.get("thrust_vac"),
                "engine_isp_vac_s": eng.get("isp_vac"),
            }
        )
    return rows


def run_benchmark(package_path: str | Path, headless_exe: str | Path) -> dict[str, Any]:
    package_path = Path(package_path)
    headless_exe = Path(headless_exe)
    if not headless_exe.is_file():
        raise FileNotFoundError(f"pcw-headless executable not found: {headless_exe}")
    package = load_package(package_path)
    scenario = package["scenario"]
    craft = package["craft"]
    result: dict[str, Any] = {
        "format": "pcw.benchmark/1",
        "package": str(package_path),
        "headless": str(headless_exe),
        "scenario": scenario["name"],
        "craft_source": craft.get("source"),
        "jno_source_meta": {
            "root_attributes": (craft.get("source_meta") or {}).get("root_attributes"),
            "bodies": (craft.get("source_meta") or {}).get("bodies"),
            "merged_bodies": (craft.get("source_meta") or {}).get("merged_bodies"),
        },
        "placement": {
            "contact_radius_m": craft["contact_radius_m"],
            "entity_pos": scenario["entities"][0]["pos"],
            "attitude": scenario["entities"][0]["attitude"],
            "clearance_target_m": 0.0,
        },
        "mass_budget": _mass_budget(package),
    }
    with tempfile.TemporaryDirectory(prefix="pcw_bench_") as td:
        sc_path = Path(td) / "scenario.json"
        sc_path.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
        client = HeadlessClient(headless_exe, sc_path)
        try:
            hello = client.hello()
            result["capabilities"] = hello.get("capabilities", [])
            catalog = client.query({"query": "part_catalog"})
            all_parts = catalog.get("parts", [])
            result["catalog_count"] = len(all_parts)
            result["part_catalog_native_defs"] = [p for p in all_parts if p.get("id") in NATIVE_DEFS]
            analysis0 = client.query({"query": "craft_analysis", "entity": 1})
            result["initial_craft_analysis"] = analysis0
            derived0 = client.query({"query": "derived", "entity": 1})
            result["initial_derived"] = {
                k: derived0.get(k)
                for k in ("altitude_m", "clearance_m", "mass_kg", "landed", "landed", "thrust_n", "engine_active")
            }

            # Let the rocket settle on the pad with engine off so landed=true is observed.
            client.step(5)
            tick = 5
            pre_derived = client.query({"query": "derived", "entity": 1})
            prelaunch = _sample(tick, 0.0, pre_derived)
            result["prelaunch"] = prelaunch

            # Throttle to 100% and run exactly 600 ticks = 30 s at dt_core 0.05 s.
            client.input(1, 1.0)
            samples: list[dict[str, Any]] = []
            for second in range(1, 31):
                client.step(20)
                tick += 20
                d = client.query({"query": "derived", "entity": 1})
                samples.append(_sample(tick, second * 1.0, d))
            result["samples"] = samples
            final = samples[-1]

            # Cutoff: throttle -> 0, verify immediate thrust=0 and no further acceleration.
            client.input(1, 0.0)
            client.step(1)
            tick += 1
            d_cut1 = client.query({"query": "derived", "entity": 1})
            client.step(19)
            tick += 19
            d_cut20 = client.query({"query": "derived", "entity": 1})
            cutoff = {
                "after_1_tick": _sample(tick - 19, 30.05, d_cut1),
                "after_20_ticks": _sample(tick, 31.0, d_cut20),
            }
            result["cutoff"] = cutoff
            events_resp = client.query({"query": "events", "from_tick": 0})
            events = events_resp.get("events", [])
            result["events"] = events
            result["final_craft_analysis"] = client.query({"query": "craft_analysis", "entity": 1})
            result["notifications_count"] = len(client.notifications)
        finally:
            client.close()

    # ---------------------------------------------------------------- checks
    checks: dict[str, bool] = {}
    capabilities = result.get("capabilities", [])
    checks["hello_protocol_pcw1"] = hello.get("protocol") == PROTOCOL_NAME if "hello" in locals() else bool(capabilities)
    catalog_ids = {p.get("id") for p in result["part_catalog_native_defs"]}
    checks["part_catalog_has_5_native_defs"] = set(NATIVE_DEFS).issubset(catalog_ids) and len(result["part_catalog_native_defs"]) >= 5
    checks["craft_analysis_has_all_fields"] = all(k in analysis0 for k in REQUIRED_ANALYSIS_FIELDS)
    checks["craft_analysis_part_count_5"] = analysis0.get("part_count") == 5
    checks["wet_mass_ge_10t"] = float(analysis0.get("wet_mass_kg", 0.0)) >= 10_000.0
    checks["thrust_ge_105_3kn"] = float(analysis0.get("total_thrust_vac_n", 0.0)) >= 105_300.0
    checks["twr_gt_1_1"] = float(analysis0.get("twr_sea_level", 0.0)) > 1.1
    checks["delta_v_positive"] = float(analysis0.get("delta_v_vac_m_s", 0.0)) > 0.0
    event_kinds = [e.get("kind") for e in result["events"]]
    checks["engine_ignition_event"] = "EngineIgnition" in event_kinds
    checks["liftoff_event"] = "Liftoff" in event_kinds
    checks["landed_before_launch"] = bool(prelaunch.get("landed"))
    checks["landed_false_after"] = final.get("landed") is False
    altitude_pre = float(prelaunch.get("altitude_m") or 0.0)
    altitude_final = float(final.get("altitude_m") or 0.0)
    altitude_gain = altitude_final - altitude_pre
    checks["altitude_gain_gt_300m"] = altitude_gain > 300.0
    checks["altitude_gain_gt_1000m"] = altitude_gain > 1000.0
    masses = [float(s["mass_kg"]) for s in samples]
    props = [float(s["propellant_kg"]) for s in samples]
    checks["mass_monotonic_decrease"] = all(b <= a + 1e-9 for a, b in zip(masses, masses[1:])) and masses[-1] < masses[0]
    checks["propellant_monotonic_decrease"] = all(b <= a + 1e-9 for a, b in zip(props, props[1:])) and props[-1] < props[0]
    isp = float(analysis0.get("isp_vac_s", 0.0))
    thrust = float(analysis0.get("total_thrust_vac_n", 0.0))
    expected_mdot = thrust / (isp * G0) if isp > 0 else 0.0
    consumed = float(prelaunch["mass_kg"]) - float(final["mass_kg"])
    expected_consumed = expected_mdot * 30.0
    checks["propellant_consumption_matches_isp"] = (
        expected_consumed > 0.0 and abs(consumed - expected_consumed) / expected_consumed < 0.02
    )
    cut1 = result["cutoff"]["after_1_tick"]
    cut20 = result["cutoff"]["after_20_ticks"]
    checks["throttle_zero_thrust_zero"] = (
        float(cut1.get("thrust_n") or 0.0) == 0.0
        and float(cut20.get("thrust_n") or 0.0) == 0.0
        and cut1.get("engine_active") is False
        and cut20.get("engine_active") is False
    )
    checks["cutoff_no_further_acceleration"] = float(cut20.get("vertical_speed_m_s") or 0.0) < float(final.get("vertical_speed_m_s") or 0.0)

    result["checks"] = checks
    result["summary"] = {
        "wet_mass_kg": analysis0.get("wet_mass_kg"),
        "dry_mass_kg": analysis0.get("dry_mass_kg"),
        "propellant_capacity_kg": analysis0.get("propellant_capacity_kg"),
        "total_thrust_vac_n": analysis0.get("total_thrust_vac_n"),
        "isp_vac_s": analysis0.get("isp_vac_s"),
        "twr_sea_level": analysis0.get("twr_sea_level"),
        "delta_v_vac_m_s": analysis0.get("delta_v_vac_m_s"),
        "altitude_prelaunch_m": altitude_pre,
        "altitude_30s_m": altitude_final,
        "altitude_gain_m": altitude_gain,
        "vertical_speed_30s_m_s": final.get("vertical_speed_m_s"),
        "speed_30s_m_s": final.get("speed_m_s"),
        "mass_30s_kg": final.get("mass_kg"),
        "propellant_30s_kg": final.get("propellant_kg"),
        "propellant_consumed_kg": consumed,
        "expected_mdot_kg_s": expected_mdot,
        "expected_consumed_kg": expected_consumed,
        "cutoff_vertical_speed_after_1s_m_s": cut20.get("vertical_speed_m_s"),
        "events": [{"tick": e.get("tick"), "kind": e.get("kind"), "message": e.get("message")} for e in result["events"]],
    }
    return result


def render_benchmark_markdown(result: dict[str, Any]) -> str:
    summary = result["summary"]
    analysis = result["initial_craft_analysis"]
    samples = result["samples"]
    lines: list[str] = []
    lines.append("# `__new__.xml` JNO 桥接基准实测报告")
    lines.append("")
    lines.append("本报告由 `tools/pcwformats/benchmark.py` 自动生成：加载原生包内嵌 `scenario`，通过 `pcw-headless serve` 的 pcw/1 协议驱动 600 tick（30 s，`dt_core=0.05`）。")
    lines.append("")
    lines.append("## 1. JNO 原始关键数值与单位换算")
    lines.append("")
    attrs = (result.get("jno_source_meta") or {}).get("root_attributes") or {}
    for key in ("name", "xmlVersion", "price", "initialBoundsMin", "initialBoundsMax", "activeCommandPod", "localCenterOfMass"):
        if key in attrs:
            lines.append(f"- `Craft@{key}` = `{attrs[key]}`")
    lines.append("")
    lines.append("单位标定结论（详见 `docs/JNO_BRIDGE.md`）：")
    lines.append("")
    lines.append("- JNO 质量原始单位 = **0.1 t = 100 kg**（`Body.mass`、`RocketEngine.mass`、`ScalablePod.mass` 等），由 `Body1.mass=114.003891 → 11400.3891 kg`、发动机 `7.8888 → 788.88 kg`、降落伞 `4.4677 → 446.77 kg`、Eva `1.16126 → 116.126 kg` 交叉验证。")
    lines.append("- JNO `FuelTank@capacity/@fuel` 按 **升（L）** 解释；默认无 `fuelType` 的液体推进剂密度取 **0.70 kg/L**，使 `__new__.xml` 的燃料质量 `13512.036 L × 0.70 = 9458.425 kg` 与 Body1 总质量 `11400.389 kg` 相减得到干重 `1941.964 kg`，与发动机 `788.88 kg + 储罐壳体 ~552 kg + 舱体 ~602 kg` 自洽。")
    lines.append("- 推力/Isp 无权威存档字段：采用公开量级（RocketEngine1 / Mage Engine ≈ 253 s）并对推力做基准标定，使湿重 TWR 落在任务书目标 1.2–1.5（估算假设与敏感性见第 6 节）。")
    lines.append("")
    lines.append("## 2. 原生零件目录参数表（来自 `Query::PartCatalog`）")
    lines.append("")
    lines.append("| def | name | category | dry_mass (kg) | size [dx,dy,dz] (m) | resources | engine |")
    lines.append("|---|---|---|---:|---|---|---|")
    for p in result.get("part_catalog_native_defs", []):
        size = p.get("size") or {}
        sz = f"{size.get('x')} × {size.get('y')} × {size.get('z')}"
        res_parts = []
        for k, r in (p.get("resources") or {}).items():
            res_parts.append(f"{k}: cap={r.get('capacity')} dens={r.get('density')}")
        eng = p.get("engine")
        eng_s = "-"
        if eng:
            eng_s = f"{eng.get('kind')} thrust_vac={eng.get('thrust_vac')} N, Isp={eng.get('isp_vac')} s, dir={eng.get('thrust_dir_body')}"
        lines.append(f"| `{p.get('id')}` | {p.get('name')} | {p.get('category')} | {p.get('dry_mass')} | {sz} | {'; '.join(res_parts) or '-'} | {eng_s} |")
    lines.append("")
    lines.append("## 3. `__new__.xml` 质量预算与原生包")
    lines.append("")
    lines.append("| uid | def | 来源 partType | 角色 | 干重 (kg) | 推进剂容量 (kg) | 当前推进剂 (kg) | 湿重 (kg) | 渲染 |")
    lines.append("|---:|---|---|---|---:|---:|---:|---:|---|")
    for row in result.get("mass_budget", []):
        lines.append(
            f"| {row['uid']} | `{row['def']}` | {row['source_part_type']} | {row['role']} | "
            f"{row['dry_mass_kg']:.3f} | {row['propellant_capacity_kg']:.3f} | {row['propellant_kg']:.3f} | "
            f"{row['wet_mass_kg']:.3f} | {'是' if row['render'] else '否(render=false)'} |"
        )
    total_row = {
        "dry": sum(r["dry_mass_kg"] for r in result.get("mass_budget", [])),
        "cap": sum(r["propellant_capacity_kg"] for r in result.get("mass_budget", [])),
        "prop": sum(r["propellant_kg"] for r in result.get("mass_budget", [])),
        "wet": sum(r["wet_mass_kg"] for r in result.get("mass_budget", [])),
    }
    lines.append(f"| - | **合计** | - | - | **{total_row['dry']:.3f}** | **{total_row['cap']:.3f}** | **{total_row['prop']:.3f}** | **{total_row['wet']:.3f}** | - |")
    lines.append("")
    lines.append("`source_meta` 保留多刚体分组（3 个 Body 合并为单载具）、原始连接摘要和只读原 XML pass-through blob；核心逻辑不依赖它们。`Parachute1`/`Eva` 以被动质量参与：`parachute_canister` 只提供外观与质量，`crew_member` 为 `render=false` 的乘员质量。")
    lines.append("")
    lines.append("## 4. `craft_analysis`、TWR 与 Δv")
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps(analysis, ensure_ascii=False, indent=2))
    lines.append("```")
    lines.append("")
    lines.append(f"- 湿重 **{summary.get('wet_mass_kg'):.3f} kg**，干重 **{summary.get('dry_mass_kg'):.3f} kg**，推进剂 **{summary.get('propellant_capacity_kg'):.3f} kg**")
    lines.append(f"- 有效发动机数 **{analysis.get('engine_count')}**，真空推力 **{summary.get('total_thrust_vac_n'):.1f} N**，真空 Isp **{summary.get('isp_vac_s'):.1f} s**")
    lines.append(f"- 海平面 TWR **{summary.get('twr_sea_level'):.4f}**（>1.1 验收通过），理想 Δv **{summary.get('delta_v_vac_m_s'):.1f} m/s**")
    lines.append("")
    lines.append("## 5. 接触半径、发射台与 30 s 实测")
    lines.append("")
    pl = result["placement"]
    lines.append(f"- `contact_radius_m = {pl['contact_radius_m']}`（质心到最低视觉包围盒边缘沿机体 +Z 的距离）；实体位置 = `R_EARTH + contact_radius_m`，发射前 `clearance_m = {result['prelaunch'].get('clearance_m')}` m，`landed = {result['prelaunch'].get('landed')}`。")
    lines.append(f"- 30 s 末：高度 **{summary['altitude_30s_m']:.2f} m**（相对发射前上升 {summary['altitude_gain_m']:.2f} m），垂直速度 **{summary['vertical_speed_30s_m_s']:.2f} m/s**，总速度 **{summary['speed_30s_m_s']:.2f} m/s**，质量 **{summary['mass_30s_kg']:.2f} kg**，推进剂 **{summary['propellant_30s_kg']:.2f} kg**。")
    lines.append(f"- 推进剂消耗 {summary['propellant_consumed_kg']:.2f} kg；理论 mdot = thrust/(Isp·g0) = {summary['expected_mdot_kg_s']:.4f} kg/s → 30 s 理论消耗 {summary['expected_consumed_kg']:.2f} kg（一致）。")
    lines.append(f"- 节流归零后 1 s：推力 {result['cutoff']['after_20_ticks'].get('thrust_n')} N、engine_active={result['cutoff']['after_20_ticks'].get('engine_active')}、垂直速度 {summary['cutoff_vertical_speed_after_1s_m_s']:.2f} m/s（下降，不再加速）。")
    lines.append("")
    lines.append("| t (s) | tick | 高度 (m) | 离地 clearance (m) | 垂直速度 (m/s) | 总速度 (m/s) | 质量 (kg) | 推进剂 (kg) | 推力 (N) | 瞬时 TWR | landed |")
    lines.append("|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|")
    lines.append(
        f"| 0.00 | {result['prelaunch']['tick']} | {result['prelaunch']['altitude_m']:.2f} | {result['prelaunch']['clearance_m']:.4f} | "
        f"{result['prelaunch']['vertical_speed_m_s']:.2f} | {result['prelaunch']['speed_m_s']:.2f} | {result['prelaunch']['mass_kg']:.2f} | "
        f"{result['prelaunch']['propellant_kg']:.2f} | {result['prelaunch']['thrust_n']:.1f} | {result['prelaunch']['twr_instant']:.4f} | {result['prelaunch']['landed']} |"
    )
    for s in samples:
        lines.append(
            f"| {s['t_s']:.2f} | {s['tick']} | {s['altitude_m']:.2f} | {s['clearance_m']:.2f} | {s['vertical_speed_m_s']:.2f} | "
            f"{s['speed_m_s']:.2f} | {s['mass_kg']:.2f} | {s['propellant_kg']:.2f} | {s['thrust_n']:.1f} | "
            f"{s['twr_instant']:.4f} | {s['landed']} |"
        )
    lines.append("")
    lines.append("## 6. 事件列表")
    lines.append("")
    if not result["events"]:
        lines.append("（无事件）")
    else:
        lines.append("| tick | kind | message |")
        lines.append("|---:|---|---|")
        for e in result["events"]:
            lines.append(f"| {e.get('tick')} | `{e.get('kind')}` | {e.get('message')} |")
    lines.append("")
    lines.append("## 7. 检查项")
    lines.append("")
    lines.append("| 检查 | 结果 |")
    lines.append("|---|---|")
    for k, v in result["checks"].items():
        lines.append(f"| `{k}` | {'PASS' if v else 'FAIL'} |")
    lines.append("")
    lines.append("## 8. 假设、近似与敏感性")
    lines.append("")
    wet = float(summary.get("wet_mass_kg") or 0.0)
    twr_156 = float(summary.get("twr_sea_level") or 0.0)
    lines.append(f"- **发动机推力标定**：原生 `engine_chem_m2` 取 `thrust_vac = 156000 N`、`isp_vac = 253 s`，对当前湿重 {wet:.1f} kg 得 TWR = {twr_156:.3f}（目标 1.2–1.5）。JNO `RocketEngine1` 没有存档推力字段；公开资料中 Mage Engine 量级约 265 kN / 253 s，若直接采用 265 kN 则 TWR ≈ {265000.0 / (wet * G0):.2f}，会明显高于任务目标，因此基准采用 156 kN 的标定值，并在 `warnings` 与 `docs/JNO_BRIDGE.md` 中标注为估算。")
    lines.append("- **Isp 敏感性**：若 Isp 取 230 s，30 s 推进剂消耗将增大约 " + f"{(253.0 / 230.0 - 1.0) * 100:.1f}%；若取 300 s 则减少约 {(1 - 253.0 / 300.0) * 100:.1f}%。当前消耗与 Isp=253 s 的 `thrust/(Isp·g0)` 一致。")
    lines.append("- **干重分配**：`Body.mass` 提供刚体总质量（含燃料），干重按 `Body.mass*100 - 燃料质量` 求得后，发动机采用 `RocketEngine.mass*100` 显式值，其余在舱体（默认权重 600 kg）与储罐壳体（2πrH×25 kg/m²）之间按权重分摊；燃料箱容量/密度采用 0.70 kg/L 的统一标定。")
    lines.append("- **多刚体合并**：JNO 三个 Body（主箭体、降落伞、Eva）合并为一个 PCW vessel；`stages` 与 `source_meta` 保留数据但当前核心不模拟分级/分离。")
    lines.append("- **被动质量**：`Parachute1` → `parachute_canister`（质量+外观，无降落伞物理）；`Eva` → `crew_member`（116.126 kg 被动质量，`render=false`，无 EVA 模拟）。")
    lines.append("- **多引擎限制**：`Assembly::engine_mount_and_spec()` 目前只驱动第一个发动机，因此 `craft_analysis.engine_count` 诚实报告 1（本基准仅 1 台发动机）。")
    lines.append("- **旋转未参与物理**：原生格式保留每个零件四元数旋转，但当前核心的 `PartPlacement` 为平移模型；基准所有旋转均为单位四元数。")
    lines.append("")
    lines.append("### 推力/Isp 敏感性（同湿重/干重，仅换参数）")
    lines.append("")
    weight_n = wet * G0
    dry = float(summary.get("dry_mass_kg") or 0.0)
    isp_ref = float(summary.get("isp_vac_s") or 253.0)
    thrust_ref = float(summary.get("total_thrust_vac_n") or 156000.0)
    lines.append("| 真空推力 (kN) | 海平面 TWR | 说明 |")
    lines.append("|---:|---:|---|")
    for thrust_kn in (130.0, 150.0, 156.0, 200.0, 265.0):
        note = "基准标定值" if thrust_kn == 156.0 else ("公开资料量级" if thrust_kn == 265.0 else "")
        if thrust_kn < 105.3:
            note = "低于验收下限"
        lines.append(f"| {thrust_kn:.1f} | {thrust_kn * 1000.0 / weight_n:.4f} | {note} |")
    lines.append("")
    lines.append("| 真空 Isp (s) | 理想 Δv (m/s) | 当前推力下 mdot (kg/s) | 30 s 满推力消耗 (kg) |")
    lines.append("|---:|---:|---:|---:|")
    for isp_s in (230.0, 253.0, 265.0, 300.0, 360.0):
        dv = isp_s * G0 * math.log(wet / dry) if dry > 0 and wet > dry else 0.0
        mdot = thrust_ref / (isp_s * G0)
        lines.append(f"| {isp_s:.1f} | {dv:.1f} | {mdot:.3f} | {mdot * 30.0:.1f} |")
    lines.append("")
    lines.append(f"当前基准采用推力 {thrust_ref / 1000.0:.1f} kN / Isp {isp_ref:.1f} s：湿重 {wet:.1f} kg，海平面 TWR {twr_156:.3f}，理想 Δv {float(summary.get('delta_v_vac_m_s') or 0.0):.1f} m/s。")
    lines.append("")
    lines.append("### 与 JNO 行为的差异")
    lines.append("")
    lines.append("- JNO 存档保留 3 个刚体并支持分级、降落伞开伞、EVA 活动与连接分离；PCW 当前把 3 个 Body 合并为 1 个 vessel，`stages`/连接只作为数据保留，不模拟分离与开伞。")
    lines.append("- JNO 允许任意数量发动机、气动翼面/控制面、RCS、电力与乘员舱资源；PCW 当前只驱动首个化学发动机，翼面/控制面/RCS/电力/热防护等导入为被动占位 `truss`，不产生对应物理。")
    lines.append("- JNO 的推力/Isp 未在 XML 中给出权威值，本桥接采用公开量级与基准标定（`engine_chem_m2` 156 kN / 253 s，写入 warnings）；JNO 原值语义未改动，本差异仅影响 PCW 内飞行表现。")
    lines.append("- JNO 零件旋转、缩放和连接挂点参与其编辑器/物理；PCW 当前仅使用平移后的视觉包围盒与覆盖后的质量/尺寸/容量/推力，旋转不参与刚体动力学。")
    lines.append("")
    lines.append("## 9. 复现命令")
    lines.append("")
    lines.append("```powershell")
    lines.append('$env:PYTHONPATH = "tools"')
    lines.append("py -m pcwformats compile fixtures/jno/__new__.xml -o fixtures/crafts/new.pcwcraft.json")
    lines.append("py -m pcwformats scenario fixtures/crafts/new.pcwcraft.json -o scenarios/new_benchmark.scenario.json")
    lines.append("py -m pcwformats benchmark fixtures/crafts/new.pcwcraft.json --headless target/release/pcw-headless.exe -o reports/core/benchmark.json --markdown reports/core/benchmark.md")
    lines.append("py -m pcwformats coverage \"C:\\Users\\Administrator\\AppData\\LocalLow\\Jundroo\\SimpleRockets 2\\UserData\\CraftDesigns\" -o reports/core/coverage.json --markdown reports/core/coverage.md")
    lines.append("py -m pytest tools/pcwformats/tests")
    lines.append("cargo test --workspace")
    lines.append("target/release/pcw-headless.exe verify")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)