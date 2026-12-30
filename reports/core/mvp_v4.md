# 核心引擎 v4（MVP）实测报告

本报告由 `tools/pcwformats/mvp_v4_report.py` 实际启动 `pcw-headless` 生成；数字均来自本次运行，不复制旧结果。对应任务书 `agent_docs/05_core_engine_v4.md` 与冻结接口 `agent_docs/06_ui_layer_v4.md` 第 2 节。

## 1. 冻结接口与坐标实现

- 统一 v4 craft-local：`+X` 右/东、`+Y` 上（鼻锥）、`+Z` 后/南；方位角自北顺时针；`Derived.coordinate_system == "craft_local"`。
- 运行时能力声明：`command:step, command:pause, command:resume, command:set_time_scale, command:load_scenario, command:send_input, command:set_state, command:configure, command:record_start, command:record_stop, command:replay, command:grant_permission, command:schedule_event, command:activate_next_stage, command:set_attitude_target, query:stage_plan, query:state, query:derived, query:events, query:causal_chain, query:snapshot, query:history, query:telemetry, query:audit, query:permissions, query:capabilities, query:recording, query:models, query:part_catalog, query:craft_analysis, ground:rigid_body, derived:gimbal_geometry, data:attachment_nodes, data:craft_connections, service:craft-serve, coords:craft_local_v4, parts:mvp_v4, damage:hp_explosion, query:trajectory, craft-serve:catalog/new/set_geometry, batch`。
- `Derived` 新增/对齐：`com_local_m`、`position_frame_m`（瞬时质心惯性坐标）、`position_root_m`、`attitude`（craft-local→ENU，`[w,x,y,z]`）、`attitude_legacy_body_to_enu`、`parts[]`、`engines[].gimbal_pivot_local_m/nozzle_exit_local_m/thrust_dir_local/exhaust_dir_local/nozzle_length_m/divergence_efficiency`，并保留 `*_legacy_m/thrust_dir_body/exhaust_dir_body` 兼容别名。
- `CraftAnalysis` 顶层含 `coordinate_system="craft_local"`、`total_mass_kg`、`dry_mass_kg`、`wet_mass_kg`、`com_local_m`、`inertia_local_kg_m2`、`parts[]`（`position_local_m/r_bottom_m/r_top_m/height_m/color/kind/mvp_visible/hp/max_hp/destroyed/alive/engine_geometry/attach_parent/attach_node`）。
- 旧零件目录全部 `mvp_visible=false`，保留打开/运行兼容；原 JNO XML 仅作为导入桥接。

## 2. 新参数与质量预算（默认三件套，实测 `craft-serve` 分析）

| 零件 | 默认形状 | 默认干重/kg | 容量/kg | HP | 默认颜色 | 可编辑参数 |
|---|---|---:|---:|---:|---|---|
| `ctrl_uncrewed` | 圆台 r_bottom=1.0 / r_top=1.0 / h=2.9 m（壁 2 mm、端盖 3 mm、加强 1.10、航电 45 kg） | 522.446685 | 0 | 600.0 | #8a9099 | r_bottom_m/r_top_m/height_m/fill/color；r∈[0.15,5]，h∈[0.30,20] m |
| `tank_steel_kerolox` | 圆台 r_bottom=1.0 / r_top=1.0 / h=3.5 m（钢 7850 kg/m³、许用 120 MPa、设计压力 0.30 MPa、最小壁厚 2.5 mm、端盖 1.5t、附件 1.10、煤油 1015 kg/m³） | 908.225710 | 12819.607490 | 900.0 | #c7d0da | r_bottom_m/r_top_m/height_m/fill/color；r∈[0.20,5]，h∈[0.40,20] m |
| `engine_kerolox_liquid` | 固定基座 0.75 m + 可摆动喷管 L=1.1 m（r_exit=0.55 m、r_throat=0.12 m、面积比 21.006944、Pc=3.0 MPa），总高 1.850000 m | 533.846154（基座 280 + 喷管 253.846154） | 0 | 700.0 | #b06a3a | max_gimbal_deg∈[0,15]（默认 8°）、nozzle_length_m∈[0.30,2.00]（默认 0.78 m）、gimbal_rate_deg_s∈[0,60]（默认 18）、min_throttle∈[0,0.8]（默认 0.05）；几何不可直接编辑 |

默认整机（fill=1）：干重 **1964.518549 kg**，推进剂容量 **12819.607490 kg**，湿重 **14784.126039 kg**，海平面 TWR **0.6680**，真空总推力 **193136.765 N**（有效，已乘 eta_div=0.965684），海平面总推力 **96844.397 N**，真空 Isp **318.6757 s**，海平面 Isp **159.7933 s**，真空 Δv **6307.493 m/s**；`com_local_m = [-0.0, -3.433702718508134, -0.0]`，`inertia_local_kg_m2 = [[34732.91126594381, 0.0, 0.0], [0.0, 10257.69151359349, 0.0], [0.0, 0.0, 34732.91126594381]]`。

- 喷管长度物理实测（craft-serve）：默认 L=0.78 m → eta=0.965684、喷管质量 253.846 kg、喷管枢轴 `pivot_local_m=[0.0, 0.17500000000000004, 0.0]`、静态喷口 `nozzle_exit_static_local_m=[0.0, -0.925, 0.0]`；编辑 `nozzle_length_m=1.1` 后总高/干重/枢轴/喷口/eta/有效 Isp 均同步更新（见第 3 节 workflow）。
- 默认满载 TWR=0.6680 的原因：喷口面积大（出口半径 0.55 m），海平面压力推力损失约 96 kN，属真空优化喷管；不改变物理常数/不放大推力，飞行验证使用 `fill=0.55`（湿重约 7754 kg，海平面 TWR≈0.000）从发射台起飞，等价于减少加注量。

### 喷口压比数据（`engine_kerolox_liquid`，实测运行生成）

**L=0.78 m**：eta_div=0.937871，F_vac=187574.14 N，Isp_vac=309.497 s

| 高度 (m) | p_a (Pa) | p_e (Pa) | p_e/p_a | 推力 (N) | mdot (kg/s) |
|---:|---:|---:|---:|---:|---:|
| 0 | 101325.00 | 14277.08 | 0.1409 | 91281.77 | 61.8010 |
| 3000 | 71192.82 | 14277.08 | 0.2005 | 119917.34 | 61.8010 |
| 10000 | 31245.10 | 14277.08 | 0.4569 | 157880.93 | 61.8010 |
| 30000 | 2971.07 | 14277.08 | 4.8054 | 184750.64 | 61.8010 |
| 50000 | 282.52 | 14277.08 | 50.5355 | 187305.65 | 61.8010 |
| 真空 | 0.00 | 14277.08 | - | 187574.14 | 61.8010 |

**L=1.80 m**：eta_div=0.986316，F_vac=197263.20 N，Isp_vac=325.484 s

| 高度 (m) | p_a (Pa) | p_e (Pa) | p_e/p_a | 推力 (N) | mdot (kg/s) |
|---:|---:|---:|---:|---:|---:|
| 0 | 101325.00 | 14277.08 | 0.1409 | 100970.83 | 61.8010 |
| 3000 | 71192.82 | 14277.08 | 0.2005 | 129606.40 | 61.8010 |
| 10000 | 31245.10 | 14277.08 | 0.4569 | 167569.99 | 61.8010 |
| 30000 | 2971.07 | 14277.08 | 4.8054 | 194439.70 | 61.8010 |
| 50000 | 282.52 | 14277.08 | 50.5355 | 196994.72 | 61.8010 |
| 真空 | 0.00 | 14277.08 | - | 197263.20 | 61.8010 |

完整 L∈{0.30,0.78,1.20,1.80,2.00} 五张表见 `reports/core/engine_nozzle.md`（由同一 `benchmark.py` 实际运行写出）。

## 3. craft-serve 载具编辑服务实测（真实 JSONL 请求/响应）

- `catalog`：共 **21** 个零件定义，MVP 三件套可直接查询；旧零件均 `mvp_visible=false`：`{'battery': False, 'capsule_mk1': False, 'capsule_mk2': False, 'crew_member': False, 'decoupler': False, 'engine_chem_l': False, 'engine_chem_m': False, 'engine_chem_m2': False, 'engine_electric': False, 'engine_ffre': False, 'engine_ntp': False, 'engine_zpinch': False, 'fuel_tank_large': False, 'fuel_tank_medium': False, 'fuel_tank_small': False, 'parachute_canister': False, 'probe_core': False, 'truss': False}`。
- `open fixtures/crafts/mvp_v4.pcwcraft.json`：ok=True，revision=0，analysis dry=1660.637999，wet=12741.617168。
- `new {"controller":"ctrl_uncrewed"}`：ok=True，revision=1，根零件 `ctrl_uncrewed`（kind=controller，position_local_m=[0.0, 0.0, 0.0]）。
- `add_part tank_steel_kerolox`（显式 geometry r_bottom=1.2/r_top=0.8/h=4，挂在 ctrl 半径 1.0 的 bottom）：**允许连接**，ok=True，warning=`['interface_radius_mismatch: 连接面半径不同：0 bottom 1.000 m / 1 top 0.800 m，按较小端面承载且不生成适配环', 'no_engine: craft has no engine part']`，tank `position_local_m=[0.0, -3.45, 0.0]`。
- `add_part engine_kerolox_liquid`（property_overrides nozzle_length_m=1.1、max_gimbal_deg=10，挂 tank bottom）：ok=True，height=1.850000，pivot_local_m=[0.0, 0.17500000000000004, 0.0]，nozzle_exit_static_local_m=[0.0, -0.925, 0.0]，eta=0.965684，干重=533.846154 kg。
- `set_geometry` 发动机 → ok=False，error.code=`not_parametric`，revision 保持 3；`set_geometry` 储罐越界 r_top=99 → error.code=`invalid_geometry`，revision 保持 3，状态未被修改。
- `set_geometry tank`（r_bottom=1.2, r_top=1.0, height=4.0）：ok=True，revision=4；tank `position_local_m=[0.0, -3.45, 0.0]`，engine `position_local_m=[0.0, -6.375, 0.0]`；tank 干重=1014.926307 kg，容量=15357.205334 kg。
- `set_property nozzle_length_m=1.2`：ok=True，revision=5，dry=2094.296069 kg，wet=17451.501403 kg，com=[[-0.0, -3.4416571699785714, -0.0]]；`set_property max_gimbal_deg=10`：ok=True；`set_property r_bottom_m`（几何键走 set_property）→ error.code=`property_not_found`。
- `undo`/`redo`/`save_as`/`open`：redo ok=True、revision=9；重开 craft 一致=True，分析一致=True；运行时 `craft_analysis` 与 craft-serve 分析一致（Rust 测试 `v4_craft_serve_workflow_geometry_properties_and_parity` 覆盖）。
- 半径不匹配：允许连接并输出 `interface_radius_mismatch` 警告；连接面按较小端面承载，不生成适配环。

## 4. 飞控与气动验证（v4 默认 3 件套，fill=0.55，full 气动 + flight_control）

- 发射台夹具：prelaunch launch_clamp=True，TWR=0.000；Stage 0 点火事件：`{'causal_parent': None, 'data': {'ambient_pressure_pa': 101285.11681695185, 'chamber_pressure_pa': 1896361.676485673, 'engine': 'Kerolox-L', 'exit_pressure_pa': 9024.838442193433, 'kind': 'chemical', 'mdot_kg_s': 39.065671660251425, 'thrust_n': 22315.00436668306, 'uid': 2}, 'entity': 1, 'id': 3, 'kind': 'EngineIgnition', 'message': 'Kerolox-L ignition', 'source': 'propulsion', 'tick': 7}`。
- 30 s 实测：离地 tick=65，高度 1246.77 m（增益 1243.42 m），末速 94.93 m/s（垂直 92.45 m/s），质量 7755.177→5905.910 kg，COM local y -3.133602→-3.112811 m（随推进剂消耗实时上移）。
- 飞控：最大姿态误差 2.6553°；t+10 s 施加 8° 倾角目标后最大误差 1.0558°；最大摆角 pitch=0.0000° / yaw=0.3692°，gimbal_saturated=False。
- 力矩实测：控制器反作用轮/陀螺最大 |τ| 三轴 = [4.2570746736631425e-12, 45.11048516335293, 3.795561255304067e-12] N·m（v4 上限 pitch/yaw 600 N·m、roll 300 N·m，不耗推进剂）；摆管最大 |τ| 三轴 = [1.0285304506741585e-11, 1538.853614046175, 0.0] N·m；满推力 8° 摆管理论力矩约 F_vac·r_pivot×sin8°≈81652.4 N·m（真空）/ 39735.6 N·m（海平面，按实时质心距枢轴 3.1278 m），陀螺力矩显著小于摆管。
- 气动/姿态：full 气动模型下姿态保持与 8° 目标跟踪收敛误差见上；事件类型=['EngineIgnition', 'Liftoff', 'StageActivated', 'StagePlanCompleted']，Stage 0 后重复激活新事件数=0（单级 plan 幂等完成）。
- 事件示例 `StageActivated`：`{"causal_parent": null, "data": {"actions": [{"label": "点火 主发动机", "parts": [2], "type": "ignite_engines"}], "name": "第一级", "skipped_actions": 0, "stage": 0}, "entity": 1, "id": 1, "kind": "StageActivated", "message": "stage 0 '第一级' activated", "source": "stage", "tick": 5}`；`EngineIgnition`：`{"causal_parent": null, "data": {"ambient_pressure_pa": 101285.11681695185, "chamber_pressure_pa": 1896361.676485673, "engine": "Kerolox-L", "exit_pressure_pa": 9024.838442193433, "kind": "chemical", "mdot_kg_s": 39.065671660251425, "thrust_n": 22315.00436668306, "uid": 2}, "entity": 1, "id": 3, "kind": "EngineIgnition", "message": "Kerolox-L ignition", "source": "propulsion", "tick": 7}`；`Liftoff`：`{"causal_parent": null, "data": {"airborne_ticks": 3, "altitude_m": 3.3990352088585496, "body": "Earth", "speed_m_s": 0.1773866775039969}, "entity": 1, "id": 4, "kind": "Liftoff", "message": "left the surface", "source": "ground", "tick": 13}`。

## 5. Stage 0/1 实测

- v4 默认 MVP 单级（Stage 0 ignite_engines）：点火事件 uid=2，`Liftoff` 事件数=1，重复 `activate_next_stage` 幂等（新增事件 0）。
- 旧五件套（含 Stage 1 shutdown_engines + parachute deploy）完整两阶段回归由 `reports/core/benchmark.md`/`benchmark.json` 覆盖（本次 `benchmark.py` 运行 51/51 检查通过，Stage 0/1 实测见第 1 节 benchmark 报告）。

## 6. 地面刚体碰撞、HP/损伤/储罐爆炸/残骸实测

- 初始：25 m 高度、-45 m/s 径向撞击（默认三件套 rigid_body，ground 域 v4 质检模型）：16.78 m / 47.32 m/s。
- 事件计数：`{'ComponentSeparated': 1, 'Explosion': 1, 'GroundContact': 3, 'GroundImpact': 3, 'Landed': 1, 'Liftoff': 1, 'PartDamaged': 4, 'PartDestroyed': 2, 'StructuralBreakup': 1}`。
- 首次 `GroundContact`：tick=11，points=[{"normal_approach_speed_m_s": 50.0945006901265, "normal_body_frame": [0.0, 0.0, -1.0], "normal_impulse_n_s": 670199.1975208144, "part_def": "engine_kerolox_liquid", "part_uid": 2, "penetration_m": 0.39666283782571554, "position_body_frame_m": [0.0, 0.0, 2.5554131897542938], "position_local_m": [0.0, -5.715, -0.0], "tangent_impulse_body_n_s": [0.0, 0.0, 0.0], "tangent_impulse_n_s": 0.0}, {"normal_approach_speed_m_s": 50.09450069012626, "normal_body_frame": [9.927798449993475e-08, 0.0, -0.9999999999999951], "normal_impulse_n_s": 0.0, "part_def": "engine_kerolox_liquid", "part_uid": 2, "penetration_m": 0.396662806160748, "position_body_frame_m": [0.6325, 0.0, 2.5554131897542938], "position_local_m": [0.0, -5.715, -0.6325], "tangent_impulse_body_n_s": [0.0, 0.0, 0.0], "tangent_impulse_n_s": 0.0}, {"normal_approach_speed_m_s": 50.09450069012626, "normal_body_frame": [7.0200136093046e-08, 7.020013607695409e-08, -0.9999999999999951], "normal_impulse_n_s": 0.0, "part_def": "engine_kerolox_liquid", "part_uid": 2, "penetration_m": 0.39666280522942543, "position_body_frame_m": [0.4472450391004913, 0.4472450391004913, 2.5554131897542938], "position_local_m": [0.4472450391004913, -5.715, -0.4472450391004913], "tangent_impulse_body_n_s": [0.0, -0.0, 0.0], "tangent_impulse_n_s": 0.0}]（含 `part_uid/part_def/position_local_m`，legacy `position_body_frame_m` 兼容）。
- `PartDamaged` 示例：`{"causal_parent": null, "data": {"cause": "ground_impact", "damage": 700.0, "def": "engine_kerolox_liquid", "hp": 0.0, "max_hp": 700.0, "uid": 2}, "entity": 1, "id": 1, "kind": "PartDamaged", "message": "part uid 2 (engine_kerolox_liquid) damaged", "source": "ground", "tick": 11}`。
- `PartDestroyed`：`{"causal_parent": null, "data": {"cause": "ground_impact", "def": "engine_kerolox_liquid", "position_local_m": [0.0, -5.715, -0.0], "uid": 2}, "entity": 1, "id": 2, "kind": "PartDestroyed", "message": "part uid 2 (engine_kerolox_liquid) destroyed", "source": "ground", "tick": 11}`。
- `Explosion`：`{"causal_parent": null, "data": {"blast_impulse_n_s": 4204.935945419753, "def": "tank_steel_kerolox", "energy_j": 221619583377.3315, "position_local_m": [0.0, -0.0, -0.0], "propellant_mass_kg": 11080.979168866575, "radius_m": 121.03176697103137, "uid": 1}, "entity": 1, "id": 10, "kind": "Explosion", "message": "tank uid 1 exploded", "source": "ground", "tick": 29}`；能量系数 20 MJ/kg、半径 2*(E/1e6)^(1/3) m、冲量 6e-5*sqrt(2mE) N·s（近场 dv 上限 30 m/s），链式上限 4，实际 Explosion 数=1。
- 结构断裂/残骸事件数：['StructuralBreakup', 'ComponentSeparated']（共 2）。
- 1800 tick 后残骸/实体（质量/速度/高度全部有限；全毁组件成为零质量 inert 残骸标记并冻结在爆炸/全毁位置，存活控制舱残骸受重力并最终落地静止）：entity 1: speed=0.0000 m/s, alt=1.748 m, mass=0.000 kg, landed=False, frame=1；entity 2: speed=0.0000 m/s, alt=1.448 m, mass=522.447 kg, landed=True, frame=1

## 7. 移除自动干预实测（触地/landed/crashed/structure_failed 不自动关车/锁姿/复位）

- 场景：距地 0.20 m、-0.5 m/s 下降，默认满载（TWR 0.73）无 stage gate、油门 1.0，发动机在触地前已产生推力；rigid_body 地面。
- 触地前（tick=1）：engine_active=True，thrust=49467.12 N，altitude=3.3534 m；触地同 tick active=True thrust=65934.35 N。
- GroundContact 触发=True（step +3 ticks）。
- 触地后 +5 ticks：engine_active=True，thrust=89235.74 N，launch_clamp=False，landed=False，control_authority=True，ground_contact=True，altitude=3.3218 m。
- 另由 Rust 集成测试 `v4_no_auto_intervention_on_touchdown_crash_or_controller_loss` 验证：手动置 tags crashed/structure_failed 后仍不切断推力且 throttle 保持 1.0；仅控制舱 HP=0 使 control_authority=false，仅发动机 HP=0 使 engine_active=false/thrust=0，互不越权。

### 事件契约示例（新事件字段）

```json
{
  "PartDamaged": {
    "causal_parent": null,
    "data": {
      "cause": "ground_impact",
      "damage": 700.0,
      "def": "engine_kerolox_liquid",
      "hp": 0.0,
      "max_hp": 700.0,
      "uid": 2
    },
    "entity": 1,
    "id": 1,
    "kind": "PartDamaged",
    "message": "part uid 2 (engine_kerolox_liquid) damaged",
    "source": "ground",
    "tick": 11
  },
  "PartDestroyed": {
    "causal_parent": null,
    "data": {
      "cause": "ground_impact",
      "def": "engine_kerolox_liquid",
      "position_local_m": [
        0.0,
        -5.715,
        -0.0
      ],
      "uid": 2
    },
    "entity": 1,
    "id": 2,
    "kind": "PartDestroyed",
    "message": "part uid 2 (engine_kerolox_liquid) destroyed",
    "source": "ground",
    "tick": 11
  },
  "Explosion": {
    "causal_parent": null,
    "data": {
      "blast_impulse_n_s": 4204.935945419753,
      "def": "tank_steel_kerolox",
      "energy_j": 221619583377.3315,
      "position_local_m": [
        0.0,
        -0.0,
        -0.0
      ],
      "propellant_mass_kg": 11080.979168866575,
      "radius_m": 121.03176697103137,
      "uid": 1
    },
    "entity": 1,
    "id": 10,
    "kind": "Explosion",
    "message": "tank uid 1 exploded",
    "source": "ground",
    "tick": 29
  }
}
```

## 8. 轨迹查询 `trajectory` 实测（亚轨道抛物线）

- 场景：5 km 高度、径向 500 m/s 上抛，1600 tick（80 s）后查询 `trajectory`。
- 返回：frame=`eci`，body=`Earth`，earth_radius_m=6371000.0，mu_m3_s2=398600441800000.0，position_eci_m=[6384707.514936457, 0.0, 0.0]，velocity_eci_m_s=[-282.040349088036, 0.0, 0.0]，altitude=13707.51 m，speed=282.04 m/s，ecc=1.000000，semi_major_axis=3194388.85 m，apoapsis=17777.69 m，periapsis=-6371000.00 m，period_s=1796.7706787971447。
- `history`：len=321，t_rel [-79.95 → 0.0] s，单调=True，历史最大高度=17777.66 m，末点高度=13707.51 m（覆盖上升与回落）。
- `predicted`：len=36，t_rel [0.0 → 31.443486878950036] s，严格单调=True，预测最大高度=13707.51 m，末点高度=0.00 m，全部有限=True。
- 实现：两体 RK4 预测（常重力+地球扁率/自转等扰动保留在 scenario orbit 域；本查询为二体解析+数值外推），撞地截断到地表并抽稀 ≤241 点；历史按 0.25 s 采样并 cap 24000 点/实体。

## 9. 测试与运行命令（真实结果）

- `cargo test --workspace --no-fail-fast` → 77 passed, 0 failed (pcw-core 18+11+12+7, pcw-protocol 12, pcw-render-host 2, pcw-verify 15)
- `py -m pytest -q tools\pcwformats\tests` → 36 passed, 1 warning
- `cargo build --release -p pcw-headless` → exit 0
- `py -m pcwformats benchmark fixtures\crafts\new.pcwcraft.json --headless target\release\pcw-headless.exe -o reports\core\benchmark.json --markdown reports\core\benchmark.md --nozzle-markdown reports\core\engine_nozzle.md` → exit 0, checks 51/51 PASS, 30s altitude=1835.4 m
- `target\release\pcw-headless.exe verify --out reports\core\verify_core_engine` → 8 / 8 passed (B1-B8 PASS)
- `py -m pcwformats.mvp_v4_report --headless target\release\pcw-headless.exe --out-json reports\core\mvp_v4.json --markdown reports\core\mvp_v4.md --benchmark reports\core\benchmark.json` → exit 0, wrote mvp_v4.json/md + v4 appendices

## 10. 遗留与 UI 对接说明

- 遗留：默认满载 TWR 0.73（真空优化喷口海平面欠膨胀损失），UI 默认新建直接试飞需降低 `fill`（约 ≤0.69）或由 UI 提供加注量/发动机地面型号；不改变物理常数或放大推力。
- UI 对接：使用 `craft-serve` 的 `catalog/new/set_geometry/add_part/set_property/undo/redo/save_as/open`；模型/渲染读取 `CraftAnalysis.parts[]` 的 `position_local_m/r_bottom_m/r_top_m/height_m/color/kind/mvp_visible` 与 `engine_geometry`；遥测读取 `Derived.coordinate_system/com_local_m/attitude/parts/engines`（v4 本地字段优先，legacy 别名保留兼容）；行星视图直接调用 `query: {"query":"trajectory","entity":1,"history_seconds":600}` 读取 `history/predicted/apoapsis_altitude_m/periapsis_altitude_m/etc`。
- 旧零件（capsule_mk1/mk2、fuel_tank_*、engine_chem_* 等）仍可打开/模拟但 `mvp_visible=false`，不暴露在 MVP 新建设计目录；原 JNO XML 仅导入桥接。

## 11. U5 核心最小同步：连接占用与几何锁定（真实运行）

对应 `agent_docs/07_ui_fix_v4_1.md` §5/§7 与 `agent_docs/06_ui_layer_v4.md` §2；本次只改编辑约束与分析字段，不改模拟物理和 ENU 姿态约定。

### 11.1 `CraftAnalysis.parts[]` 新增字段

每个零件（含 MVP 三件套与兼容旧零件）增加机器可读字段，语义直接由 `connections` 两端端点推导，与现有 `attach_parent` / `attach_node`（父件节点）/ `attach_self_node`（自身节点）一致：

```json
"node_occupancy": {"top": "occupied" | "free", "bottom": "occupied" | "free"},
"geometry_locks": {"top": true | false, "bottom": true | false, "height": true | false}
```

- 占用规则：本零件通过自身节点接父件，或已有子件接在该节点上，该端即 `occupied`；否则 `free`。连接关系仍完整保留在 `connections`、`attach_parent`、`attach_node`、`attach_self_node`、`attach_children` 中。
- 锁规则：`geometry_locks.top/bottom` 对应同端是否 occupied；`geometry_locks.height = top && bottom`（两端均占用时高度锁死）。
- 真实 release `craft-serve` 输出（ctrl uid0 / tank uid1 / engine uid2 依次下接）：
  - ctrl：`node_occupancy={"top":"free","bottom":"occupied"}`，`geometry_locks={"top":false,"bottom":true,"height":false}`。
  - tank（挂 ctrl 下且下挂 engine）：`node_occupancy={"top":"occupied","bottom":"occupied"}`，`geometry_locks={"top":true,"bottom":true,"height":true}`。
  - engine：`node_occupancy={"top":"occupied","bottom":"free"}`，`geometry_locks={"top":true,"bottom":false,"height":false}`。

### 11.2 `craft-serve set_geometry` 校验与错误语义

- 修改已占用端半径（`r_top_m` / `r_bottom_m`）返回 `ok=false`、`error.code="node_occupied"`，`revision` 与 `craft` 保持不变；错误消息写明占用端、占用连接（父件 uid 或子件 uid）及应先拆下的连接。
- 高度修改：两端均占用返回 `node_occupied` 并列出两端连接；仅单端占用时只允许未占用端沿远离占用端方向拉伸，占用端平面在 `craft.parts[].position_local_m` 与子树重排后保持固定；两端均空闲时顶/底半径可调，高度按现有约定从底端延伸（不得同时移动两端）。
- 请求中携带未变化的已占用端数值不会被拒绝（允许 UI 发送完整 geometry 载荷）。
- 真实 release `craft-serve` 负例/正例实测（脚本经 `target\release\pcw-headless.exe craft-serve --script ...` 执行）：

| 请求 | 结果 | 真实返回/状态 |
|---|---|---|
| `set_geometry uid=1 r_top_m=1.1`（tank 顶接父件） | `ok=false` | `error.code="node_occupied"`，`revision=3` 不变；消息含 `top node of uid 1 ... parent uid 0 node 'bottom' -> uid 1 top`，提示先 detach parent uid 0 |
| `set_geometry uid=1 r_bottom_m=1.1`（tank 底接子件） | `ok=false` | `error.code="node_occupied"`，`revision=3` 不变；消息含 `bottom node of uid 1 ... child uid 2 node 'top'`，提示先 remove/detach child uid 2 |
| `set_geometry uid=1 height_m=4.5`（tank 两端占用） | `ok=false` | `error.code="node_occupied"`，`revision=3` 不变；消息含 top 与 bottom 两端占用及 `remove child uid 2 or detach parent uid 0` |
| `remove_part uid=2`（拆下发动机） | `ok=true` | `revision=4`；tank 占用变为 `top=occupied,bottom=free`，`geometry_locks.height=false` |
| `set_geometry uid=1 r_bottom_m=1.15,height_m=4.6`（空闲底端） | `ok=true` | `revision=5`；tank `height_m=4.6`、位置 `[0,-3.75,0]`，被占用顶面保持在 y=-1.45 m 不变 |
| `set_geometry uid=0 height_m=3.9`（控制器底端占用、顶端自由） | `ok=true` | `revision=6`；控制器中心 `[0,0.5,0]`，底面 y=-1.45 m 固定；tank 仍在 `[0,-3.75,0]`，子树位置不变 |

### 11.3 测试与 release 二进制

- `cargo test -p pcw-core --test v4_engine --no-fail-fast` → **8 passed, 0 failed**（含新增 `v4_u5_geometry_occupancy_locks_and_edit_rules` 与调整后的 `v4_craft_serve_workflow_geometry_properties_and_parity`）。
- U5 测试覆盖：占用 top/bottom 半径修改拒绝（消息含端与连接、revision/craft 不变）、两端占用高度拒绝、拆下子件后占用解锁、空闲端半径/高度修改成功且占用端平面固定、根零件单端占用高度拉伸底端平面固定且子树位置不变、两端空闲时顶半径可调且高度从底端延伸、含未变化占用端数值的完整载荷成功、保存/重开与运行时 `craft_analysis` 一致、旧夹具打开兼容。
- `cargo test --workspace --no-fail-fast` → **78 passed, 0 failed**（pcw-core 18+11+12+8=49、pcw-protocol 12、pcw-render-host 2、pcw-verify 15）。
- `cargo build --release -p pcw-headless` → 成功；`target\release\pcw-headless.exe` 修改时间 **2026-12-30 12:22:37**，晚于源码 `craft_edit.rs`（12:13:36）、`simulation.rs`（12:20:04）、`builder.rs`（12:20:03）、`derived.rs`（12:20:05）与 `tests\v4_engine.rs`（12:20:11）。
- 坐标帧：`CraftAnalysis.parts[].position_local_m` 与 `Derived` 的 `com_local_m`/发动机本地枢轴与喷口位置使用同一 craft-local 帧（与 `craft.parts[].position_local_m` 对齐）；普通载具根控制舱在原点时与旧结果完全一致；根控制舱空闲端高度拉伸时根坐标随固定端锚定平移（如 id9 中根中心 `[0,0.5,0]`，底端平面与 tank 子树保持固定）。
- 兼容性：仅向 `CraftAnalysis.parts[]` 追加字段，未改动 `pcw-protocol` 类型/命令枚举；保留原有 `connections`/`attach_*` 字段；旧 JNO、旧五件套打开/只读与现有 v4 物理、飞控逻辑未改动。
