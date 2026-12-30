# `__new__.xml` JNO 桥接基准实测报告（v4 原生参数 + craft-local + 多点刚体地面）

本报告由 `tools/pcwformats/benchmark.py` 自动生成（v4 更新了 Derived.engines craft-local 字段、目录 MVP 三件套与 HP/爆炸事件能力校验）：加载原生包内嵌 `scenario`，通过 `pcw-headless serve` 的 pcw/1 协议驱动 600 tick（30 s，`dt_core=0.05`）。

## 1. 参数来源与 JNO 输入事实

- `Craft@name` = `New`
- `Craft@xmlVersion` = `14`
- `Craft@price` = `2024638`
- `Craft@initialBoundsMin` = `-1.003338,-5.720462,-1.003338`
- `Craft@initialBoundsMax` = `1.003338,4.251756,1.003338`
- `Craft@activeCommandPod` = `0`

- 外部 JNO XML 仅用于 **拓扑、零件位置、视觉包围盒/尺寸、充填比例（fill）与 activationStage**；不再使用 JNO 的 `Body.mass × 100 kg`、`RocketEngine.mass` 或 0.7 kg/L 密度标定作为 PCW 物理真值。
- 质量、干重、推进剂容量、发动机推力/Isp/喷嘴参数、降落伞面积/Cd 全部来自核心原生 `PartDef` 标称值（`Query::PartCatalog`）；`scenario.entities[0].parts[]` 不再含 per-instance 质量/资源/发动机 `overrides`。
- 包内 `craft.stage_plan` 由 `activationStage` 生成：第 0 级点火发动机，第 1 级自动补 `shutdown_engines` 再展开降落伞。

## 2. 原生零件目录参数表（来自 `Query::PartCatalog`）

| def | name | category | dry_mass (kg) | size [dx,dy,dz] (m) | resources | engine / parachute |
|---|---|---|---:|---|---|---|
| `capsule_mk2` | Capsule Mk2 | command | 950.0 | 2.0 × 2.0 × 2.9 | power: cap=3600000.0 dens=0.0 | - |
| `crew_member` | Crew Member | command | 80.0 | 0.4 × 0.4 × 0.9 | - | - |
| `engine_chem_m2` | Liquid Engine M2 | engine | 560.0 | 1.8 × 1.8 × 2.9 | - | chemical thrust_vac=130000.0 N, Isp=290.0 s, prop=kerolox/kerolox, AR=8.0, Pc=4320826.0 Pa, r_exit=0.17 m, h_design=2800.0 m |
| `fuel_tank_medium` | Fuel Tank M | fuel | 420.0 | 2.0 × 2.0 × 3.5 | kerolox: cap=6400.0 dens=1.0 | - |
| `parachute_canister` | Parachute Canister | structure | 65.0 | 0.7 × 0.7 × 0.35 | - | parachute: A=60.0 m², Cd=1.4 |

## 3. 原生载具质量预算（无 per-instance 覆盖）

| uid | def | 来源 partType | 角色 | 干重 (kg) | 推进剂容量 (kg) | 当前推进剂 (kg) | 湿重 (kg) | fill | 渲染 |
|---:|---|---|---|---:|---:|---:|---:|---:|---|
| 0 | `capsule_mk2` | CommandPod4 | command | 950.000 | 0.000 | 0.000 | 950.000 | 1.0 | 是 |
| 1 | `parachute_canister` | Parachute1 | parachute | 65.000 | 0.000 | 0.000 | 65.000 | 0.0 | 是 |
| 2 | `fuel_tank_medium` | Fuselage1 | tank | 420.000 | 6400.000 | 6400.000 | 6820.000 | 1.0 | 是 |
| 3 | `engine_chem_m2` | RocketEngine1 | engine | 560.000 | 0.000 | 0.000 | 560.000 | 0.0 | 是 |
| 4 | `crew_member` | Eva | crew | 80.000 | 0.000 | 0.000 | 80.000 | 0.0 | 否(render=false) |
| - | **合计** | - | - | **2075.000** | **6400.000** | **6400.000** | **8475.000** | - | - |

默认载具预算：干重约 **2,075 kg**（舱 950 + 储罐 420 + 发动机 560 + 伞舱 65 + 乘员 80），推进剂 `kerolox` **6,400 kg**，湿重约 **8,475 kg**。`crew_member` 以 `render=false` 的 80 kg 乘员质量参与；`parachute_canister` 为 65 kg + 60 m²/Cd 1.4 可展开伞。

## 4. `CraftAnalysis`、海平面/真空性能

```json
{
  "com_local_m": [
    -0.0,
    -2.985530973451328,
    0.0
  ],
  "coordinate_system": "craft_local",
  "delta_v_vac_m_s": 4001.861004912256,
  "dry_mass_kg": 2075.0,
  "engine_count": 1,
  "entity": 1,
  "environment": {
    "body": "Earth",
    "sea_level_pressure_pa": 101325.0,
    "surface_gravity_m_s2": 9.820250487063928
  },
  "inertia_local_kg_m2": [
    [
      28176.342402286144,
      0.0,
      0.0
    ],
    [
      0.0,
      5489.841666666666,
      0.0
    ],
    [
      0.0,
      0.0,
      28176.342402286144
    ]
  ],
  "isp_sl_s": 269.47803354143844,
  "isp_vac_s": 290.0,
  "part_count": 5,
  "parts": [
    {
      "alive": true,
      "attach_children": [
        1,
        2,
        4
      ],
      "attach_node": null,
      "attach_parent": null,
      "attach_self_node": null,
      "category": "command",
      "color": "#9aa4b0",
      "com_relative_local_m": [
        0.0,
        2.985530973451328,
        -0.0
      ],
      "def": "capsule_mk2",
      "destroyed": false,
      "dry_mass_kg": 950.0,
      "height_m": 2.9,
      "hp": 600.0,
      "kind": "structure",
      "max_hp": 600.0,
      "mvp_visible": false,
      "name": "Capsule Mk2",
      "position_local_m": [
        0.0,
        -0.0,
        -0.0
      ],
      "position_m": [
        0.0,
        0.0,
        -2.985530973451328
      ],
      "propellant_capacity_kg": 0.0,
      "propellant_mass_kg": 0.0,
      "r_bottom_m": 1.0,
      "r_top_m": 1.0,
      "uid": 0,
      "wet_mass_kg": 950.0
    },
    {
      "alive": true,
      "attach_children": [],
      "attach_node": "top",
      "attach_parent": 0,
      "attach_self_node": "bottom",
      "category": "structure",
      "color": "#9aa4b0",
      "com_relative_local_m": [
        0.0,
        4.610530973451327,
        -0.0
      ],
      "def": "parachute_canister",
      "destroyed": false,
      "dry_mass_kg": 65.0,
      "height_m": 0.35,
      "hp": 600.0,
      "kind": "structure",
      "max_hp": 600.0,
      "mvp_visible": false,
      "name": "Parachute Canister",
      "position_local_m": [
        0.0,
        1.6249999999999996,
        -0.0
      ],
      "position_m": [
        0.0,
        0.0,
        -4.610530973451327
      ],
      "propellant_capacity_kg": 0.0,
      "propellant_mass_kg": 0.0,
      "r_bottom_m": 0.35,
      "r_top_m": 0.35,
      "uid": 1,
      "wet_mass_kg": 65.0
    },
    {
      "alive": true,
      "attach_children": [
        3
      ],
      "attach_node": "bottom",
      "attach_parent": 0,
      "attach_self_node": "top",
      "category": "fuel",
      "color": "#9aa4b0",
      "com_relative_local_m": [
        0.0,
        -0.2144690265486725,
        -0.0
      ],
      "def": "fuel_tank_medium",
      "destroyed": false,
      "dry_mass_kg": 420.0,
      "height_m": 3.5,
      "hp": 600.0,
      "kind": "structure",
      "max_hp": 600.0,
      "mvp_visible": false,
      "name": "Fuel Tank M",
      "position_local_m": [
        0.0,
        -3.2,
        -0.0
      ],
      "position_m": [
        0.0,
        0.0,
        0.2144690265486725
      ],
      "propellant_capacity_kg": 6400.0,
      "propellant_mass_kg": 6400.0,
      "r_bottom_m": 1.0,
      "r_top_m": 1.0,
      "uid": 2,
      "wet_mass_kg": 6820.0
    },
    {
      "alive": true,
      "attach_children": [],
      "attach_node": "bottom",
      "attach_parent": 2,
      "attach_self_node": "top",
      "category": "engine",
      "color": "#9aa4b0",
      "com_relative_local_m": [
        0.0,
        -3.4144690265486726,
        -0.0
      ],
      "def": "engine_chem_m2",
      "destroyed": false,
      "dry_mass_kg": 560.0,
      "height_m": 2.9,
      "hp": 600.0,
      "kind": "structure",
      "max_hp": 600.0,
      "mvp_visible": false,
      "name": "Liquid Engine M2",
      "position_local_m": [
        0.0,
        -6.4,
        -0.0
      ],
      "position_m": [
        0.0,
        0.0,
        3.4144690265486726
      ],
      "propellant_capacity_kg": 0.0,
      "propellant_mass_kg": 0.0,
      "r_bottom_m": 0.9,
      "r_top_m": 0.9,
      "uid": 3,
      "wet_mass_kg": 560.0
    },
    {
      "alive": true,
      "attach_children": [],
      "attach_node": "interior",
      "attach_parent": 0,
      "attach_self_node": "mount",
      "category": "command",
      "color": "#9aa4b0",
      "com_relative_local_m": [
        0.0,
        2.985530973451328,
        -0.0
      ],
      "def": "crew_member",
      "destroyed": false,
      "dry_mass_kg": 80.0,
      "height_m": 0.9,
      "hp": 600.0,
      "kind": "structure",
      "max_hp": 600.0,
      "mvp_visible": false,
      "name": "Crew Member",
      "position_local_m": [
        0.0,
        -0.0,
        -0.0
      ],
      "position_m": [
        0.0,
        0.0,
        -2.985530973451328
      ],
      "propellant_capacity_kg": 0.0,
      "propellant_mass_kg": 0.0,
      "r_bottom_m": 0.2,
      "r_top_m": 0.2,
      "uid": 4,
      "wet_mass_kg": 80.0
    }
  ],
  "propellant_capacity_kg": 6400.0,
  "propellant_kg": 6400.0,
  "stages": [
    {
      "burn_time_s": 140.0087876923077,
      "delta_v_vac_m_s": 4001.861004912256,
      "dry_mass_kg": 2075.0,
      "engine_count": 1,
      "index": 0,
      "isp_sl_s": 269.47803354143844,
      "isp_vac_s": 290.0,
      "name": "第一级",
      "part_count": 1,
      "propellant_kg": 6400.0,
      "thrust_sl_n": 120800.4977944379,
      "thrust_vac_n": 129999.99999999999,
      "twr_sl": 1.4534775945344283,
      "wet_mass_kg": 8475.0
    },
    {
      "burn_time_s": 0.0,
      "delta_v_vac_m_s": 0.0,
      "dry_mass_kg": 2075.0,
      "engine_count": 0,
      "index": 1,
      "isp_sl_s": 0.0,
      "isp_vac_s": 0.0,
      "name": "第二级",
      "part_count": 2,
      "propellant_kg": 0.0,
      "thrust_sl_n": 0.0,
      "thrust_vac_n": 0.0,
      "twr_sl": 0.0,
      "wet_mass_kg": 2075.0
    }
  ],
  "total_mass_kg": 8475.0,
  "total_thrust_sl_n": 120800.4977944379,
  "total_thrust_vac_n": 129999.99999999999,
  "twr_sea_level": 1.4534775945344283,
  "validation": {
    "warnings": [
      {
        "child_radius_m": 0.9,
        "child_uid": 3,
        "code": "interface_radius_mismatch",
        "message": "连接面半径不同：2 bottom 1.000 m / 3 top 0.900 m，按较小端面承载且不生成适配环",
        "parent_radius_m": 1.0,
        "parent_uid": 2,
        "severity": "warning"
      }
    ]
  },
  "wet_mass_kg": 8475.0
}
```

- 湿重 **8475.000 kg**，干重 **2075.000 kg**，推进剂 **6400.000 kg**
- 发动机数 **1**；真空推力 **130000.0 N**，海平面推力 **120800.5 N**（压力推力项已计入）
- 真空 Isp **290.00 s**，海平面 Isp **269.48 s**
- 海平面 TWR **1.4535**（1.4–1.6 验收通过），真空理想 Δv **4001.9 m/s**；满推力燃烧约 **140.0 s**
- `environment`：body = `Earth`，surface_gravity = 9.82025 m/s²，sea_level_pressure = 101325.0 Pa

### 与 v1 标定基准对照

| 指标 | v1（JNO 标定，已废弃） | v2（物理自洽原生参数） |
|---|---:|---:|
| 湿重 (kg) | 11963.284 | 8475.000 |
| 干重 (kg) | 2504.859 | 2075.000 |
| 推进剂容量 (kg) | 9458.425 | 6400.000 |
| 真空推力 (N) | 156000.0 | 130000.0 |
| 海平面推力 (N) | 156000.0（旧模型无喷口） | 120800.5 |
| 真空 Isp (s) | 253.0 | 290.0 |
| 海平面 TWR | 1.3297 | 1.4535 |
| 理想 Δv (m/s) | 3879.4 | 4001.9 |
| 30 s 高度 (m) | 1801.76 | 1835.42 |
| 30 s 上升 (m) | 1796.03 | 1830.56 |
| 30 s 垂直速度 (m/s) | 131.22 | 108.48 |
| 30 s 质量 (kg) | 10077.01 | 7108.08 |

## 5. 喷口热力学状态表摘要（完整表见 `reports/core/engine_nozzle.md`）

| 高度 (m) | p_a (Pa) | p_e (Pa) | p_e/p_a | 推力 (N) | mdot (kg/s) |
|---:|---:|---:|---:|---:|---:|
| 0 | 101325.00 | 72887.81 | 0.7193 | 120800.50 | 45.7114 |
| 3000 | 71192.82 | 72887.81 | 1.0238 | 123536.26 | 45.7114 |
| 10000 | 31245.10 | 72887.81 | 2.3328 | 127163.19 | 45.7114 |
| 30000 | 2971.07 | 72887.81 | 24.5325 | 129730.25 | 45.7114 |
| 50000 | 282.52 | 72887.81 | 257.9953 | 129974.35 | 45.7114 |
| 真空 | 0.00 | 72887.81 | - | 130000.00 | 45.7114 |

设计高度 `design_altitude_m = 2800 m`（表内 3000 m 行 p_e/p_a≈1.02）；海平面推力比真空低 **9199.5 N**（环境压力项 p_a·A_e）。

## 6. 接触半径、发射台与 30 s 实测

- `contact_radius_m = 4.864469027`，`com = [0.0, 0.0, 0.855992973]`；实体位置 = `R_EARTH + contact_radius_m`（v3 `collision_model=rigid_body`）。发射前 5 tick：`launch_clamp = True`、`ground_contact = True`、`landed = False`、`ground_clearance_m = 0.0`；压紧静置不发 `GroundContact/GroundImpact/Landed`。
- 30 s 末：高度 **1835.42 m**（相对发射前上升 1830.56 m），垂直速度 **108.48 m/s**，总速度 **108.48 m/s**，质量 **7108.08 kg**，推进剂 **5033.08 kg**。
- 推进剂消耗 1366.92 kg；满推力理论 mdot = thrust_vac/(Isp_vac·g0) = 45.7114 kg/s → 30 s 理论消耗 1371.34 kg（一致）。
- 节流归零后 1 s：推力 0.0 N、engine_active=False、垂直速度 94.21 m/s。
- 全程最大姿态误差 0.000°（local_enu 目标保持；摆管/RCS 诊断见 samples/derived）。

| t (s) | tick | 高度 (m) | 离地 clearance (m) | 垂直速度 (m/s) | 总速度 (m/s) | 质量 (kg) | 推进剂 (kg) | 推力 (N) | 瞬时 TWR | 级 | 姿态误差 (°) | landed/clamp |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 0.00 | 5 | 4.86 | -0.0000 | 0.00 | 0.00 | 8475.00 | 6400.00 | 0.0 | 0.0000 | -1 | 0.00 | False/True |
| 1.00 | 25 | 6.46 | 1.59 | 3.37 | 3.37 | 8433.71 | 6358.71 | 120776.0 | 1.4603 | 0 | 0.00 | False/False |
| 2.00 | 45 | 12.45 | 7.58 | 7.90 | 7.90 | 8388.00 | 6313.00 | 120813.5 | 1.4687 | 0 | 0.00 | False/False |
| 3.00 | 65 | 22.99 | 18.13 | 12.47 | 12.47 | 8342.29 | 6267.29 | 120824.7 | 1.4769 | 0 | 0.00 | False/False |
| 4.00 | 85 | 38.12 | 33.26 | 17.07 | 17.07 | 8296.58 | 6221.58 | 120840.7 | 1.4852 | 0 | 0.00 | False/False |
| 5.00 | 105 | 57.86 | 53.00 | 21.68 | 21.68 | 8250.86 | 6175.86 | 120861.7 | 1.4937 | 0 | 0.00 | False/False |
| 6.00 | 125 | 82.21 | 77.35 | 26.27 | 26.27 | 8205.15 | 6130.15 | 120887.6 | 1.5024 | 0 | 0.00 | False/False |
| 7.00 | 145 | 111.15 | 106.29 | 30.84 | 30.84 | 8159.44 | 6084.44 | 120918.4 | 1.5112 | 0 | 0.00 | False/False |
| 8.00 | 165 | 144.65 | 139.78 | 35.37 | 35.37 | 8113.73 | 6038.73 | 120953.8 | 1.5201 | 0 | 0.00 | False/False |
| 9.00 | 185 | 182.64 | 177.78 | 39.83 | 39.83 | 8068.02 | 5993.02 | 120993.9 | 1.5292 | 0 | 0.00 | False/False |
| 10.00 | 205 | 225.07 | 220.20 | 44.22 | 44.22 | 8022.31 | 5947.31 | 121038.5 | 1.5385 | 0 | 0.00 | False/False |
| 11.00 | 225 | 271.85 | 266.98 | 48.51 | 48.51 | 7976.60 | 5901.60 | 121087.5 | 1.5480 | 0 | 0.00 | False/False |
| 12.00 | 245 | 322.88 | 318.01 | 52.71 | 52.71 | 7930.88 | 5855.88 | 121140.6 | 1.5576 | 0 | 0.00 | False/False |
| 13.00 | 265 | 378.06 | 373.20 | 56.80 | 56.80 | 7885.17 | 5810.17 | 121197.7 | 1.5673 | 0 | 0.00 | False/False |
| 14.00 | 285 | 437.28 | 432.42 | 60.77 | 60.77 | 7839.46 | 5764.46 | 121258.7 | 1.5773 | 0 | 0.00 | False/False |
| 15.00 | 305 | 500.42 | 495.56 | 64.62 | 64.62 | 7793.75 | 5718.75 | 121323.2 | 1.5874 | 0 | 0.00 | False/False |
| 16.00 | 325 | 567.35 | 562.49 | 68.34 | 68.34 | 7748.04 | 5673.04 | 121391.0 | 1.5976 | 0 | 0.00 | False/False |
| 17.00 | 345 | 637.95 | 633.09 | 71.94 | 71.94 | 7702.33 | 5627.33 | 121462.0 | 1.6080 | 0 | 0.00 | False/False |
| 18.00 | 365 | 712.09 | 707.23 | 75.40 | 75.40 | 7656.62 | 5581.62 | 121536.0 | 1.6186 | 0 | 0.00 | False/False |
| 19.00 | 385 | 789.64 | 784.78 | 78.74 | 78.74 | 7610.90 | 5535.90 | 121612.7 | 1.6294 | 0 | 0.00 | False/False |
| 20.00 | 405 | 870.48 | 865.62 | 81.96 | 81.96 | 7565.19 | 5490.19 | 121692.0 | 1.6403 | 0 | 0.00 | False/False |
| 21.00 | 425 | 954.48 | 949.62 | 85.06 | 85.06 | 7519.48 | 5444.48 | 121773.5 | 1.6514 | 0 | 0.00 | False/False |
| 22.00 | 445 | 1041.54 | 1036.67 | 88.04 | 88.04 | 7473.77 | 5398.77 | 121857.2 | 1.6626 | 0 | 0.00 | False/False |
| 23.00 | 465 | 1131.52 | 1126.66 | 90.91 | 90.91 | 7428.06 | 5353.06 | 121942.8 | 1.6740 | 0 | 0.00 | False/False |
| 24.00 | 485 | 1224.34 | 1219.47 | 93.68 | 93.68 | 7382.35 | 5307.35 | 122030.2 | 1.6856 | 0 | 0.00 | False/False |
| 25.00 | 505 | 1319.88 | 1315.01 | 96.35 | 96.35 | 7336.64 | 5261.64 | 122119.1 | 1.6973 | 0 | 0.00 | False/False |
| 26.00 | 525 | 1418.05 | 1413.19 | 98.93 | 98.93 | 7290.92 | 5215.92 | 122209.5 | 1.7092 | 0 | 0.00 | False/False |
| 27.00 | 545 | 1518.77 | 1513.91 | 101.43 | 101.43 | 7245.21 | 5170.21 | 122301.2 | 1.7213 | 0 | 0.00 | False/False |
| 28.00 | 565 | 1621.96 | 1617.09 | 103.85 | 103.85 | 7199.50 | 5124.50 | 122393.9 | 1.7336 | 0 | 0.00 | False/False |
| 29.00 | 585 | 1727.53 | 1722.66 | 106.19 | 106.19 | 7153.79 | 5078.79 | 122487.7 | 1.7460 | 0 | 0.00 | False/False |
| 30.00 | 605 | 1835.42 | 1830.56 | 108.48 | 108.48 | 7108.08 | 5033.08 | 122582.4 | 1.7586 | 0 | 0.00 | False/False |

## 7. Stage 0/1 行为实测

- 初始 `stage_plan` 查询：{"completed": false, "current_stage": -1, "entity": 1, "has_plan": true, "next_stage": 0, "stages": [{"actions": [{"label": "点火 主发动机", "parts": [3], "type": "ignite_engines"}], "index": 0, "name": "第一级"}, {"actions": [{"label": "关机 主发动机", "parts": [3], "type": "shutdown_engines"}, {"label": "展开降落伞", "parts": [1], "type": "deploy_parachute"}], "index": 1, "name": "第二级"}]}
- `activate_next_stage` Stage 0 返回：`changed=True`, `current_stage=0`, `next_stage=1`；动作执行后首秒 `EngineIgnition(uid=3)` 与 `Liftoff` 事件产生。
- 1 s 后 `stage_plan` 查询：{"completed": false, "current_stage": 0, "entity": 1, "has_plan": true, "next_stage": 1, "stages": [{"actions": [{"label": "点火 主发动机", "parts": [3], "type": "ignite_engines"}], "index": 0, "name": "第一级"}, {"actions": [{"label": "关机 主发动机", "parts": [3], "type": "shutdown_engines"}, {"label": "展开降落伞", "parts": [1], "type": "deploy_parachute"}], "index": 1, "name": "第二级"}]}
- `activate_next_stage` Stage 1 返回：`changed=True`, `current_stage=1`, `next_stage=None`；执行 `shutdown_engines [3]` + `deploy_parachute [1]`。
- 再次调用 `activate_next_stage`：`changed=False`, `completed=True`，新增事件数 = **0**（幂等、不重复发事件）。
- Stage 1 后 1 tick：`engine_active=False`, `thrust_n=0.0`, `parachutes=[{"canopy_area_m2": 60.0, "deployed": true, "drag_coefficient": 1.4, "loaded": true, "uid": 1}]`
- Stage 1 后 1 s：垂直速度 **52.54 m/s**（关闭前节流 0 后 1 s 为 94.21 m/s；降落伞阻力显著减速），质量 7108.08 kg。

## 8. 事件列表

| tick | kind | data | message |
|---:|---|---|---|
| 5 | `StageActivated` | `{"actions": [{"label": "点火 主发动机", "parts": [3], "type": "ignite_engines"}], "name": "第一级", "skipped_actions": 0, "stage": 0}` | stage 0 '第一级' activated |
| 6 | `EngineIgnition` | `{"ambient_pressure_pa": 101267.02925738921, "chamber_pressure_pa": 1472361.9447735373, "engine": "Chem-M2", "exit_pressure_pa": 24837.20422831888, "kind": "chemical", "mdot_kg_s": 15.576593460047363, "thrust_n": 35104.479149648476, "uid": 3}` | Chem-M2 ignition |
| 11 | `Liftoff` | `{"airborne_ticks": 3, "altitude_m": 4.93348691239953, "body": "Earth", "speed_m_s": 0.3630347086673921}` | left the surface |
| 606 | `EngineCutoff` | `{"engine": "Chem-M2", "kind": "chemical", "reason": "throttle_or_shutdown", "uid": 3}` | Chem-M2 cutoff |
| 625 | `ParachuteDeployed` | `{"canopy_area_m2": 60.0, "drag_coefficient": 1.4, "uid": 1}` | parachute 1 deployed |
| 625 | `StageActivated` | `{"actions": [{"label": "关机 主发动机", "parts": [3], "type": "shutdown_engines"}, {"label": "展开降落伞", "parts": [1], "type": "deploy_parachute"}], "name": "第二级", "skipped_actions": 0, "stage": 1}` | stage 1 '第二级' activated |
| 625 | `StagePlanCompleted` | `{"completed": true, "stages": 2}` | stage plan completed |

## 9. 检查项

| 检查 | 结果 |
|---|---|
| `hello_protocol_pcw1` | PASS |
| `part_catalog_has_5_native_defs` | PASS |
| `craft_analysis_has_all_fields` | PASS |
| `craft_analysis_part_count_5` | PASS |
| `parts_mass_sum_consistent` | PASS |
| `wet_mass_about_8_5t` | PASS |
| `dry_mass_about_2075kg` | PASS |
| `thrust_vac_130kn` | PASS |
| `thrust_sl_below_vac` | PASS |
| `thrust_sl_about_120_8kn` | PASS |
| `twr_between_1_4_and_1_6` | PASS |
| `delta_v_about_4km_s` | PASS |
| `stage_analysis_two_stages` | PASS |
| `stage0_analysis_ok` | PASS |
| `stage1_analysis_no_engine_prop` | PASS |
| `environment_present` | PASS |
| `initial_stage_not_started` | PASS |
| `initial_flight_control_target_present` | PASS |
| `stage0_activated_event` | PASS |
| `engine_ignition_event` | PASS |
| `engine_ignition_has_uid` | PASS |
| `liftoff_event` | PASS |
| `prelaunch_no_fake_ground_events` | PASS |
| `prelaunch_on_launch_clamp` | PASS |
| `landed_false_after` | PASS |
| `stage0_query_running` | PASS |
| `altitude_gain_gt_300m` | PASS |
| `altitude_gain_gt_1000m` | PASS |
| `mass_monotonic_decrease` | PASS |
| `propellant_monotonic_decrease` | PASS |
| `propellant_consumption_matches_isp` | PASS |
| `throttle_zero_thrust_zero` | PASS |
| `cutoff_no_further_acceleration` | PASS |
| `flight_control_tracks_target` | PASS |
| `derived_engine_fields_complete` | PASS |
| `mvp_catalog_has_three_parts` | PASS |
| `legacy_parts_hidden_from_mvp` | PASS |
| `derived_engine_gimbal_geometry_consistent` | PASS |
| `derived_engine_unlit_static_geometry` | PASS |
| `derived_engine_sl_thrust_physics` | PASS |
| `ambient_pressure_decreases_with_altitude` | PASS |
| `derived_actuators_present` | PASS |
| `stage1_activated_event` | PASS |
| `stage_plan_completed_event` | PASS |
| `stage1_shutdown_engine_event` | PASS |
| `parachute_deployed_event` | PASS |
| `stage1_plan_query_completed` | PASS |
| `stage1_repeat_idempotent` | PASS |
| `parachute_deployed_in_derived` | PASS |
| `stage1_engine_inactive` | PASS |
| `parachute_drag_slows_descent` | PASS |

## 10. 参数来源、假设与已知差异

- **原生参数**：`capsule_mk2` 950 kg（仅保留 3.6 MJ 无质量电力资源）、`crew_member` 80 kg render=false、`parachute_canister` 65 kg + 60 m²/Cd 1.4、`fuel_tank_medium` 420 kg + 6,400 kg `kerolox`、`engine_chem_m2` 560 kg + 130 kN/290 s/γ1.2/面积比 8/腔压 4.320826 MPa/出口半径 0.17 m/设计高度 2800 m/最小节流 0.4/摆管 ±8°。
- **喷口半径偏离建议值**：任务书建议 0.45–0.60 m 与 130 kN/290 s/TWR 1.45–1.55 不可同时成立（r=0.55 m 时海平面环境压力损失约 96 kN，海平面推力仅约 34 kN）。物理自洽解取 r=0.17 m，出口半径由核心目录/协议真实输出，UI 不得写死。
- **多级分析**：尚未实现多刚体级间分离；`CraftAnalysis.stages[]` 把全部推进剂归到最早点火级，后续级 `propellant=0`、`engine_count=0`、`delta_v=0`，质量沿用整箭干重。后续级实际分离质量分配列入 `12_OpenItems.md`。
- **JNO 差异**：JNO 存档按 3 个刚体、分级、开伞与 EVA 运行；PCW 本轮实现单刚体载具 + stage 计划（点火/关机/开伞）；JNO 质量/推力字段不再参与 PCW 物理参数。
- **气动/飞控**：默认场景启用 `flight_control` + `atmosphere.aero_model=full`，逐件气动压心/法向力/阻尼与降落伞阻力生效；详细飞控/气动验证见 `reports/core/flight_control.md`。

## 11. 复现命令

```powershell
$env:PYTHONPATH = "tools"
py -m pcwformats compile fixtures/jno/__new__.xml -o fixtures/crafts/new.pcwcraft.json
py -m pcwformats scenario fixtures/crafts/new.pcwcraft.json -o scenarios/new_benchmark.scenario.json
py -m pcwformats benchmark fixtures/crafts/new.pcwcraft.json --headless target/release/pcw-headless.exe -o reports/core/benchmark.json --markdown reports/core/benchmark.md --nozzle-markdown reports/core/engine_nozzle.md
py -m pcwformats coverage "C:\Users\Administrator\AppData\LocalLow\Jundroo\SimpleRockets 2\UserData\CraftDesigns" -o reports/core/coverage.json --markdown reports/core/coverage.md
py -m pytest tools/pcwformats/tests
cargo test --workspace
target/release/pcw-headless.exe verify
```
