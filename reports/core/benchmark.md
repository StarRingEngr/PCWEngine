# `__new__.xml` JNO 桥接基准实测报告

本报告由 `tools/pcwformats/benchmark.py` 自动生成：加载原生包内嵌 `scenario`，通过 `pcw-headless serve` 的 pcw/1 协议驱动 600 tick（30 s，`dt_core=0.05`）。

## 1. JNO 原始关键数值与单位换算

- `Craft@name` = `New`
- `Craft@xmlVersion` = `14`
- `Craft@price` = `2024638`
- `Craft@initialBoundsMin` = `-1.003338,-5.720462,-1.003338`
- `Craft@initialBoundsMax` = `1.003338,4.251756,1.003338`
- `Craft@activeCommandPod` = `0`
- `Craft@localCenterOfMass` = `0,-2.969288,0`

单位标定结论（详见 `docs/JNO_BRIDGE.md`）：

- JNO 质量原始单位 = **0.1 t = 100 kg**（`Body.mass`、`RocketEngine.mass`、`ScalablePod.mass` 等），由 `Body1.mass=114.003891 → 11400.3891 kg`、发动机 `7.8888 → 788.88 kg`、降落伞 `4.4677 → 446.77 kg`、Eva `1.16126 → 116.126 kg` 交叉验证。
- JNO `FuelTank@capacity/@fuel` 按 **升（L）** 解释；默认无 `fuelType` 的液体推进剂密度取 **0.70 kg/L**，使 `__new__.xml` 的燃料质量 `13512.036 L × 0.70 = 9458.425 kg` 与 Body1 总质量 `11400.389 kg` 相减得到干重 `1941.964 kg`，与发动机 `788.88 kg + 储罐壳体 ~552 kg + 舱体 ~602 kg` 自洽。
- 推力/Isp 无权威存档字段：采用公开量级（RocketEngine1 / Mage Engine ≈ 253 s）并对推力做基准标定，使湿重 TWR 落在任务书目标 1.2–1.5（估算假设与敏感性见第 6 节）。

## 2. 原生零件目录参数表（来自 `Query::PartCatalog`）

| def | name | category | dry_mass (kg) | size [dx,dy,dz] (m) | resources | engine |
|---|---|---|---:|---|---|---|
| `capsule_mk2` | Capsule Mk2 | command | 600.0 | 2.0 × 2.0 × 2.9 | power: cap=3600000.0 dens=0.0; propellant: cap=1000.0 dens=1.0 | - |
| `crew_member` | Crew Member | command | 80.0 | 0.4 × 0.4 × 0.9 | - | - |
| `engine_chem_m2` | Liquid Engine M2 | engine | 780.0 | 1.8 × 1.8 × 2.9 | - | chemical thrust_vac=156000.0 N, Isp=253.0 s, dir={'x': 0.0, 'y': 0.0, 'z': -1.0} |
| `fuel_tank_medium` | Fuel Tank M | fuel | 550.0 | 2.0 × 2.0 × 3.5 | propellant: cap=6000.0 dens=1.0 | - |
| `parachute_canister` | Parachute Canister | structure | 120.0 | 0.7 × 0.7 × 0.35 | - | - |

## 3. `__new__.xml` 质量预算与原生包

| uid | def | 来源 partType | 角色 | 干重 (kg) | 推进剂容量 (kg) | 当前推进剂 (kg) | 湿重 (kg) | 渲染 |
|---:|---|---|---|---:|---:|---:|---:|---|
| 0 | `capsule_mk2` | CommandPod4 | command | 601.725 | 3410.859 | 3410.859 | 4012.584 | 是 |
| 1 | `parachute_canister` | Parachute1 | parachute | 446.769 | 0.000 | 0.000 | 446.769 | 是 |
| 2 | `fuel_tank_medium` | Fuselage1 | tank | 551.359 | 6047.566 | 6047.566 | 6598.925 | 是 |
| 3 | `engine_chem_m2` | RocketEngine1 | engine | 788.880 | 0.000 | 0.000 | 788.880 | 是 |
| 4 | `crew_member` | Eva | crew | 116.126 | 0.000 | 0.000 | 116.126 | 否(render=false) |
| - | **合计** | - | - | **2504.859** | **9458.425** | **9458.425** | **11963.284** | - |

`source_meta` 保留多刚体分组（3 个 Body 合并为单载具）、原始连接摘要和只读原 XML pass-through blob；核心逻辑不依赖它们。`Parachute1`/`Eva` 以被动质量参与：`parachute_canister` 只提供外观与质量，`crew_member` 为 `render=false` 的乘员质量。

## 4. `craft_analysis`、TWR 与 Δv

```json
{
  "delta_v_vac_m_s": 3879.4453496857777,
  "dry_mass_kg": 2504.8585680310002,
  "engine_count": 1,
  "entity": 1,
  "isp_vac_s": 253.0,
  "part_count": 5,
  "propellant_capacity_kg": 9458.425292969001,
  "propellant_kg": 9458.425292969001,
  "total_thrust_vac_n": 156000.0,
  "twr_sea_level": 1.3296995296010623,
  "wet_mass_kg": 11963.283861000002
}
```

- 湿重 **11963.284 kg**，干重 **2504.859 kg**，推进剂 **9458.425 kg**
- 有效发动机数 **1**，真空推力 **156000.0 N**，真空 Isp **253.0 s**
- 海平面 TWR **1.3297**（>1.1 验收通过），理想 Δv **3879.4 m/s**

## 5. 接触半径、发射台与 30 s 实测

- `contact_radius_m = 5.72354427`（质心到最低视觉包围盒边缘沿机体 +Z 的距离）；实体位置 = `R_EARTH + contact_radius_m`，发射前 `clearance_m = -1.9981349907993717e-10` m，`landed = True`。
- 30 s 末：高度 **1801.76 m**（相对发射前上升 1796.03 m），垂直速度 **131.22 m/s**，总速度 **131.22 m/s**，质量 **10077.01 kg**，推进剂 **7572.15 kg**。
- 推进剂消耗 1886.27 kg；理论 mdot = thrust/(Isp·g0) = 62.8758 kg/s → 30 s 理论消耗 1886.27 kg（一致）。
- 节流归零后 1 s：推力 0.0 N、engine_active=False、垂直速度 121.41 m/s（下降，不再加速）。

| t (s) | tick | 高度 (m) | 离地 clearance (m) | 垂直速度 (m/s) | 总速度 (m/s) | 质量 (kg) | 推进剂 (kg) | 推力 (N) | 瞬时 TWR | landed |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 0.00 | 5 | 5.72 | -0.0000 | 0.00 | 0.00 | 11963.28 | 9458.43 | 0.0 | 0.0000 | True |
| 1.00 | 25 | 7.67 | 1.95 | 3.26 | 3.26 | 11900.41 | 9395.55 | 156000.0 | 1.3367 | False |
| 2.00 | 45 | 12.91 | 7.19 | 6.58 | 6.58 | 11837.53 | 9332.67 | 156000.0 | 1.3438 | False |
| 3.00 | 65 | 21.52 | 15.79 | 9.98 | 9.98 | 11774.66 | 9269.80 | 156000.0 | 1.3510 | False |
| 4.00 | 85 | 33.55 | 27.83 | 13.44 | 13.44 | 11711.78 | 9206.92 | 156000.0 | 1.3583 | False |
| 5.00 | 105 | 49.09 | 43.37 | 16.98 | 16.98 | 11648.90 | 9144.05 | 156000.0 | 1.3656 | False |
| 6.00 | 125 | 68.20 | 62.48 | 20.59 | 20.59 | 11586.03 | 9081.17 | 156000.0 | 1.3730 | False |
| 7.00 | 145 | 90.97 | 85.24 | 24.27 | 24.27 | 11523.15 | 9018.29 | 156000.0 | 1.3805 | False |
| 8.00 | 165 | 117.45 | 111.73 | 28.03 | 28.03 | 11460.28 | 8955.42 | 156000.0 | 1.3881 | False |
| 9.00 | 185 | 147.73 | 142.01 | 31.86 | 31.86 | 11397.40 | 8892.54 | 156000.0 | 1.3957 | False |
| 10.00 | 205 | 181.88 | 176.16 | 35.77 | 35.77 | 11334.53 | 8829.67 | 156000.0 | 1.4035 | False |
| 11.00 | 225 | 219.98 | 214.26 | 39.75 | 39.75 | 11271.65 | 8766.79 | 156000.0 | 1.4113 | False |
| 12.00 | 245 | 262.10 | 256.38 | 43.81 | 43.81 | 11208.77 | 8703.92 | 156000.0 | 1.4192 | False |
| 13.00 | 265 | 308.33 | 302.61 | 47.95 | 47.95 | 11145.90 | 8641.04 | 156000.0 | 1.4272 | False |
| 14.00 | 285 | 358.74 | 353.01 | 52.17 | 52.17 | 11083.02 | 8578.16 | 156000.0 | 1.4353 | False |
| 15.00 | 305 | 413.40 | 407.68 | 56.47 | 56.47 | 11020.15 | 8515.29 | 156000.0 | 1.4435 | False |
| 16.00 | 325 | 472.41 | 466.69 | 60.85 | 60.85 | 10957.27 | 8452.41 | 156000.0 | 1.4518 | False |
| 17.00 | 345 | 535.84 | 530.12 | 65.31 | 65.31 | 10894.40 | 8389.54 | 156000.0 | 1.4602 | False |
| 18.00 | 365 | 603.78 | 598.05 | 69.86 | 69.86 | 10831.52 | 8326.66 | 156000.0 | 1.4686 | False |
| 19.00 | 385 | 676.30 | 670.58 | 74.48 | 74.48 | 10768.64 | 8263.79 | 156000.0 | 1.4772 | False |
| 20.00 | 405 | 753.50 | 747.77 | 79.20 | 79.20 | 10705.77 | 8200.91 | 156000.0 | 1.4859 | False |
| 21.00 | 425 | 835.45 | 829.73 | 84.00 | 84.00 | 10642.89 | 8138.03 | 156000.0 | 1.4947 | False |
| 22.00 | 445 | 922.25 | 916.53 | 88.88 | 88.88 | 10580.02 | 8075.16 | 156000.0 | 1.5035 | False |
| 23.00 | 465 | 1013.98 | 1008.26 | 93.85 | 93.85 | 10517.14 | 8012.28 | 156000.0 | 1.5125 | False |
| 24.00 | 485 | 1110.73 | 1105.01 | 98.92 | 98.92 | 10454.27 | 7949.41 | 156000.0 | 1.5216 | False |
| 25.00 | 505 | 1212.59 | 1206.87 | 104.07 | 104.07 | 10391.39 | 7886.53 | 156000.0 | 1.5308 | False |
| 26.00 | 525 | 1319.65 | 1313.93 | 109.31 | 109.31 | 10328.51 | 7823.65 | 156000.0 | 1.5402 | False |
| 27.00 | 545 | 1432.01 | 1426.28 | 114.65 | 114.65 | 10265.64 | 7760.78 | 156000.0 | 1.5496 | False |
| 28.00 | 565 | 1549.74 | 1544.02 | 120.08 | 120.08 | 10202.76 | 7697.90 | 156000.0 | 1.5591 | False |
| 29.00 | 585 | 1672.96 | 1667.24 | 125.60 | 125.60 | 10139.89 | 7635.03 | 156000.0 | 1.5688 | False |
| 30.00 | 605 | 1801.76 | 1796.03 | 131.22 | 131.22 | 10077.01 | 7572.15 | 156000.0 | 1.5786 | False |

## 6. 事件列表

| tick | kind | message |
|---:|---|---|
| 1 | `GroundContact` | surface contact |
| 1 | `GroundImpact` | surface impact |
| 1 | `Landed` | landed |
| 6 | `EngineIgnition` | Chem-M2 ignition |
| 6 | `Liftoff` | left the surface |
| 606 | `EngineCutoff` | Chem-M2 cutoff |

## 7. 检查项

| 检查 | 结果 |
|---|---|
| `hello_protocol_pcw1` | PASS |
| `part_catalog_has_5_native_defs` | PASS |
| `craft_analysis_has_all_fields` | PASS |
| `craft_analysis_part_count_5` | PASS |
| `wet_mass_ge_10t` | PASS |
| `thrust_ge_105_3kn` | PASS |
| `twr_gt_1_1` | PASS |
| `delta_v_positive` | PASS |
| `engine_ignition_event` | PASS |
| `liftoff_event` | PASS |
| `landed_before_launch` | PASS |
| `landed_false_after` | PASS |
| `altitude_gain_gt_300m` | PASS |
| `altitude_gain_gt_1000m` | PASS |
| `mass_monotonic_decrease` | PASS |
| `propellant_monotonic_decrease` | PASS |
| `propellant_consumption_matches_isp` | PASS |
| `throttle_zero_thrust_zero` | PASS |
| `cutoff_no_further_acceleration` | PASS |

## 8. 假设、近似与敏感性

- **发动机推力标定**：原生 `engine_chem_m2` 取 `thrust_vac = 156000 N`、`isp_vac = 253 s`，对当前湿重 11963.3 kg 得 TWR = 1.330（目标 1.2–1.5）。JNO `RocketEngine1` 没有存档推力字段；公开资料中 Mage Engine 量级约 265 kN / 253 s，若直接采用 265 kN 则 TWR ≈ 2.26，会明显高于任务目标，因此基准采用 156 kN 的标定值，并在 `warnings` 与 `docs/JNO_BRIDGE.md` 中标注为估算。
- **Isp 敏感性**：若 Isp 取 230 s，30 s 推进剂消耗将增大约 10.0%；若取 300 s 则减少约 15.7%。当前消耗与 Isp=253 s 的 `thrust/(Isp·g0)` 一致。
- **干重分配**：`Body.mass` 提供刚体总质量（含燃料），干重按 `Body.mass*100 - 燃料质量` 求得后，发动机采用 `RocketEngine.mass*100` 显式值，其余在舱体（默认权重 600 kg）与储罐壳体（2πrH×25 kg/m²）之间按权重分摊；燃料箱容量/密度采用 0.70 kg/L 的统一标定。
- **多刚体合并**：JNO 三个 Body（主箭体、降落伞、Eva）合并为一个 PCW vessel；`stages` 与 `source_meta` 保留数据但当前核心不模拟分级/分离。
- **被动质量**：`Parachute1` → `parachute_canister`（质量+外观，无降落伞物理）；`Eva` → `crew_member`（116.126 kg 被动质量，`render=false`，无 EVA 模拟）。
- **多引擎限制**：`Assembly::engine_mount_and_spec()` 目前只驱动第一个发动机，因此 `craft_analysis.engine_count` 诚实报告 1（本基准仅 1 台发动机）。
- **旋转未参与物理**：原生格式保留每个零件四元数旋转，但当前核心的 `PartPlacement` 为平移模型；基准所有旋转均为单位四元数。

### 推力/Isp 敏感性（同湿重/干重，仅换参数）

| 真空推力 (kN) | 海平面 TWR | 说明 |
|---:|---:|---|
| 130.0 | 1.1081 |  |
| 150.0 | 1.2786 |  |
| 156.0 | 1.3297 | 基准标定值 |
| 200.0 | 1.7047 |  |
| 265.0 | 2.2588 | 公开资料量级 |

| 真空 Isp (s) | 理想 Δv (m/s) | 当前推力下 mdot (kg/s) | 30 s 满推力消耗 (kg) |
|---:|---:|---:|---:|
| 230.0 | 3526.8 | 69.163 | 2074.9 |
| 253.0 | 3879.4 | 62.876 | 1886.3 |
| 265.0 | 4063.5 | 60.029 | 1800.9 |
| 300.0 | 4600.1 | 53.025 | 1590.8 |
| 360.0 | 5520.2 | 44.188 | 1325.6 |

当前基准采用推力 156.0 kN / Isp 253.0 s：湿重 11963.3 kg，海平面 TWR 1.330，理想 Δv 3879.4 m/s。

### 与 JNO 行为的差异

- JNO 存档保留 3 个刚体并支持分级、降落伞开伞、EVA 活动与连接分离；PCW 当前把 3 个 Body 合并为 1 个 vessel，`stages`/连接只作为数据保留，不模拟分离与开伞。
- JNO 允许任意数量发动机、气动翼面/控制面、RCS、电力与乘员舱资源；PCW 当前只驱动首个化学发动机，翼面/控制面/RCS/电力/热防护等导入为被动占位 `truss`，不产生对应物理。
- JNO 的推力/Isp 未在 XML 中给出权威值，本桥接采用公开量级与基准标定（`engine_chem_m2` 156 kN / 253 s，写入 warnings）；JNO 原值语义未改动，本差异仅影响 PCW 内飞行表现。
- JNO 零件旋转、缩放和连接挂点参与其编辑器/物理；PCW 当前仅使用平移后的视觉包围盒与覆盖后的质量/尺寸/容量/推力，旋转不参与刚体动力学。

## 9. 复现命令

```powershell
$env:PYTHONPATH = "tools"
py -m pcwformats compile fixtures/jno/__new__.xml -o fixtures/crafts/new.pcwcraft.json
py -m pcwformats scenario fixtures/crafts/new.pcwcraft.json -o scenarios/new_benchmark.scenario.json
py -m pcwformats benchmark fixtures/crafts/new.pcwcraft.json --headless target/release/pcw-headless.exe -o reports/core/benchmark.json --markdown reports/core/benchmark.md
py -m pcwformats coverage "C:\Users\Administrator\AppData\LocalLow\Jundroo\SimpleRockets 2\UserData\CraftDesigns" -o reports/core/coverage.json --markdown reports/core/coverage.md
py -m pytest tools/pcwformats/tests
cargo test --workspace
target/release/pcw-headless.exe verify
```
