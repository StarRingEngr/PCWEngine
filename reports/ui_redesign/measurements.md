# PCWEngine UI 重做 · 实测数据（自动采集）

所有数值来自真实 `pcw-headless` 引擎帧（`Derived / State / Events`）与 Qt 窗口计时；原始数据见 `measurements.json`。

## 1. 载具包与身份

- 载具包：`D:\PCWEngine\fixtures\crafts\new.pcwcraft.json`
- 文档：New · pcw.craft/1 · 来源标识「原生载具」
- 规格行：pcw.craft/1 · 5 件 · 2 级 · 湿重 11,963 kg
- 部件总数 / 渲染数：5 / 4；uid 列表 [0, 1, 2, 3, 4]；连续 = 是
- 3D 场景部件节点 / QML 部件节点：4 / 4
- 分析来源：核心 craft_analysis

| uid | def_id | 角色 | 渲染 | 尺寸 (m) |
|---:|---|---|---|---|
| 0 | capsule_mk2 | command | 是 | [2.0, 2.0, 2.9] |
| 1 | parachute_canister | parachute | 是 | [0.7, 0.7, 0.35] |
| 2 | fuel_tank_medium | tank | 是 | [2.0, 2.0, 3.5] |
| 3 | engine_chem_m2 | engine | 是 | [1.8, 1.8, 2.9] |
| 4 | crew_member | crew | 否（列表可选） | [0.4, 0.4, 0.9] |

## 2. 首飞阶段帧状态（真实引擎）

| 阶段 | Tick | T+ (s) | 高度/间隙 (m) | 垂直速度 (m/s) | 总速度 (m/s) | 总质量 (kg) | 推进剂 (kg) | 节流 | 推力 (kN) | 推重比 | 引擎 | landed | HUD 阶段 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|
| 发射前（待机） | 55 | 2.75 | -0.00 | 0.00 | 0.00 | 11,963.3 | 9,458.4 | 0% | 0.0 | 0.00 | 关机 | True | 待机待发 |
| 选中储罐（待机） | 74 | 3.70 | -0.00 | 0.00 | 0.00 | 11,963.3 | 9,458.4 | 0% | 0.0 | 0.00 | 关机 | True | 待机待发 |
| 点火 | 91 | 4.55 | 0.57 | 1.62 | 1.62 | 11,931.8 | 9,427.0 | 100% | 156.0 | 1.33 | 工作中 | False | 上升 |
| 离台（clearance > 0.25 m） | 103 | 5.15 | 2.32 | 3.59 | 3.59 | 11,894.1 | 9,389.3 | 100% | 156.0 | 1.34 | 工作中 | False | 上升 |
| 飞行 HUD（上升） | 151 | 7.55 | 21.38 | 11.70 | 11.70 | 11,743.2 | 9,238.4 | 100% | 156.0 | 1.35 | 工作中 | False | 上升 |
| 关机（节流归零后） | 316 | 15.80 | 233.33 | 24.79 | 24.79 | 11,306.2 | 8,801.4 | 0% | 0.0 | 0.00 | 关机 | False | 关机滑行 |
| 重置后 | 11 | 0.55 | -0.00 | 0.00 | 0.00 | 11,963.3 | 9,458.4 | 0% | 0.0 | 0.00 | 关机 | True | 待机待发 |

## 3. 性能与启动耗时

- 冷启动（UiController 创建 → 首帧到达）：**0.98 s**（目标 ≤ 6.0 s）；其中控制器初始化 0.67 s
- 空闲 FPS（1 s 窗口）：138.8；帧统计 {'window_1s': 138.8, 'frames_total': 257, 'instant_fps': 137.8, 'avg_fps_recent': 137.9, 'p95_frame_ms': 8.29}
- 飞行 FPS（上升段逐 0.8 s 窗口采样）：[102.9, 102.6, 103.1]；均值 **102.9**（目标 ≥ 50）
- 窗口环境：[1600, 1000] @ DPR 1.0，PySide6 6.12.1 / Qt 6.12.1

## 4. 验收检查项

| 检查项 | 结果 |
|---|---|
| handshake_first_frame | PASS |
| uids_contiguous | PASS |
| scene_nodes_match_doc | PASS |
| ui_chip_is_native_or_scenario | PASS |
| summary_has_values | PASS |
| tank_selected | PASS |
| ignition_ok | PASS |
| ignition_thrust_positive | PASS |
| propellant_below_initial | PASS |
| liftoff_ok | PASS |
| flight_fps_ge_50 | PASS |
| help_visible | PASS |
| layout_1280x720_applied | PASS |
| layout_1920x1080_applied | PASS |
| cutoff_ok | PASS |
| propellant_stops_at_cutoff | PASS |
| propellant_dropped_after_ignition | PASS |
| primary_action_after_cutoff | PASS |
| reset_new_generation | PASS |
| reset_tick_le_1 | PASS |
| reset_phase_standby | PASS |
| reset_engine_off | PASS |
| reset_altitude_zero | PASS |
| reset_mass_restored | PASS |
| legacy_loaded | PASS |
| legacy_scene_nodes_match | PASS |
| legacy_ignition_ok | PASS |
| shot:01_prelaunch.png | PASS |
| shot:02_part_selected.png | PASS |
| shot:03_ignition.png | PASS |
| shot:04_liftoff.png | PASS |
| shot:05_flight_hud.png | PASS |
| shot:06_help.png | PASS |
| shot:07_layout_1280x720.png | PASS |
| shot:08_layout_1920x1080.png | PASS |
| shot:legacy_first_flight.png | PASS |
| no_qml_errors | PASS |

总体结果：**PASS**

## 5. 截图清单

| 文件 | 结果 | 说明 |
|---|---|---|
| 01_prelaunch.png | PASS | 默认原生载具在台待命（概览 + 部件列表 + 3D 站点） |
| 02_part_selected.png | PASS | 选中储罐：3D 高亮 + 标注 + 详情卡 |
| 03_ignition.png | PASS | 点火：尾焰、地烟、遥测切换 |
| 04_liftoff.png | PASS | 离台爬升 |
| 05_flight_hud.png | PASS | 飞行 HUD（遥测 / 事件 / FPS） |
| 06_help.png | PASS | 操作指南浮层 |
| 07_layout_1280x720.png | PASS | 最小窗口 1280×720 响应式布局 |
| 08_layout_1920x1080.png | PASS | 1920×1080 响应式布局 |
| 09_after_cutoff.png | PASS | 节流归零 / 关机后滑行（附加证据） |
| 10_after_reset.png | PASS | 重置后回到待机待发（附加证据） |
| legacy_first_flight.png | PASS | 旧场景 scenarios/rocket_first_flight.json 回归 |
| legacy_ignition.png | PASS | 旧场景点火回归（附加证据） |

## 6. 事件与提示

- 本次运行 Qt 消息总数：0；QML 错误：无
- 载具提示（5 条）：
  - multi_body_merged: 3 source rigid bodies merged into one PCW vessel (bodies: 1, 2, 3)
  - parachute_passive: parachute canister contributes mass and visual only; parachute deployment physics is not simulated
  - crew_member_passive: crew members carry mass with render=false; no EVA/crew simulation
  - engine_performance_estimated: native engine_chem_m2 calibrated at 156000 N / 253 s for benchmark TWR 1.2-1.5 (see docs/JNO_BRIDGE.md)
  - staging_not_simulated: activation stages preserved in craft.stages for data/future use; current core does not simulate staging/decoupling
