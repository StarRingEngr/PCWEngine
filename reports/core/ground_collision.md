# v3 多点刚体地面碰撞实测报告

本报告对应 `crates/pcw-core/src/domain/ground.rs`（`collision_model = "rigid_body"`）及
`crates/pcw-core/tests/v3_engine.rs`、`crates/pcw-core/examples/v3_ground_probe.rs`。
所有数字均来自本轮 release 构建实测（2026-12-29）：

```powershell
cargo run --release -p pcw-core --example v3_ground_probe -- all
cargo test --workspace
cargo test --release -p pcw-core --test v3_engine
```

基准载具：`fixtures/crafts/new.pcwcraft.json` / `scenarios/new_benchmark.scenario.json`
（5 件原生载具，干重 2075 kg，满箱推进剂 6400 kg，湿重 8475 kg，COM z=0.855993 m，
`contact_radius_m=4.864469 m`，`dt_core=0.05 s`，20 Hz）。

## 1. 模型选择与兼容

- `domains.ground.collision_model` 缺省为 `"legacy"`（旧的单球面/单点接触，逐行保留旧实现），
  仅显式 `"rigid_body"` 启用新求解器；未知模型或非法参数在 `GroundConfig::from_config` 报错。
- 旧场景（`rocket_first_flight.json`、`rocket_assembly_launch.json`、`b2_reentry_ballistic.json`、
  `ground_rover.json`、`fixed_step_multi_domain.json`）均未写 `collision_model`，仍走 legacy；
  `v3_ground_legacy_scenario_stays_deterministic` 验证旧场景重复运行结果逐位一致，旧 v2 测试全部通过。
- `Scenario` 构建实体时若为 rigid 模式写入实体 tag `ground_collision_model=rigid_body`，
  飞控/大气据此使用新语义；UI 不需要推导。
- 求解器质量：使用装配真实惯量张量（逐件箱体/点质量已在 v2 实现，非各向同性占位）；
  接触冲量用完整 `I⁻¹` 计算有效质量与角速度更新。

## 2. 配置参数与质量预算

### 2.1 v3 新增参数（`domains.ground`，serde 缺省保证旧场景兼容）

| 字段 | 默认值 | 说明 |
|---|---:|---|
| `collision_model` | `"legacy"` | `"legacy"` / `"rigid_body"` |
| `contact_restitution` | `0.05` | 垂直接触恢复系数（低速阈以下取 0） |
| `restitution_velocity_threshold_m_s` | `0.5` | 低于该法向接近速度不反弹 |
| `contact_tolerance_m` | `0.01` | 接触检测容差（表面距离 ≤ +0.01 m 即进入接触） |
| `contact_slop_m` | `0.002` | 位置修正目标残留穿透（允许的数值 slop） |
| `position_correction_fraction` | `1.0` | 穿透位置修正比例（直接消去到 slop，避免 20 Hz 下重力步进累计穿透） |
| `max_contact_iterations` | `16` | 顺序冲量 PGS 迭代次数 |
| `impact_event_threshold_m_s` | `0.6` | 触发子事件 `GroundImpact` 的法向撞击速度阈值 |
| `rigid_crash_speed_m_s` | `12.0` | `crashed` 判定法向撞击速度阈值（实体 tag `crash_speed` 可覆盖） |
| `stable_landed_ticks` | `20` | 连续稳定支撑 tick 数（20×0.05=1.0 s）才发 `Landed` |
| `stable_linear_speed_m_s` | `1.0` | 稳定支撑线速度阈值 |
| `stable_min_contacts` | `3` | 稳定支撑所需同时接触采样点数（避免单点瞬时“假着陆”） |
| `stable_angular_speed_rad_s` | `0.35` | 稳定支撑角速度阈值 |
| `contact_release_ticks` | `3` | 连续脱离 ticks（0.15 s）才确认 `Liftoff` |
| `static_friction_mu` | `null` → `friction_mu` | 静摩擦系数，默认等于 `friction_mu`（0.3） |
| `dynamic_friction_mu` | `null` → `0.8×friction_mu` | 动摩擦系数，默认 0.24 |
| `static_friction_speed_m_s` | `0.05` | 切向滑移速度低于该值用静摩擦，否则用动摩擦 |
| `clamp_capture_m` | `0.01` | 初始 tick 发射台压紧捕捉距离（另允许 ≤10× 穿透下限） |
| `clamp_release_twr` | `1.02` | 推力 > 当地重量 × 该系数才释放压紧 |
| `structural_load_duration_s` | `0.03` | 接触冲量折算结构载荷的平滑时间窗（见 4.4） |

既有 `friction_mu`、`crash_speed` 等字段保持不变；JNO 编译器新生成的 ground 域显式写入
`collision_model:"rigid_body"`、`static_friction_mu:0.3`、`dynamic_friction_mu:0.24`、
`contact_restitution:0.05`、`clamp_capture_m:0.01`，其余用默认。

### 2.2 质量预算（实测支撑）

- 稳定支撑要求同时 ≥3 个采样点、线速度 ≤1 m/s、角速度 ≤0.35 rad/s 持续 20 tick（1 s），
  高速/翻倒过程不会误发 `Landed`；倾斜 20° 初态在翻倒过程中未提前报 `Landed`。
- 接触求解后残留穿透稳定在 `contact_slop_m=0.002 m`（实测所有落地稳态 `ground_clearance_m=-0.002000 m`），
  相对 9.7 m 高火箭为 0.02% 尺度。
- 初始压紧捕捉阈值 `0.01 m`：基准摆放在接触点 clearance≈0 时稳定捕捉；轻着陆从 0.04 m 高度
  下落时首 tick 间隙 0.0277 m > 捕捉阈值，不会被误当发射台压紧。
- 结构载荷平滑窗口 `0.03 s`（实际 `max(dt, 0.03)=0.05 s`）使 0.98 m/s 轻着陆、2.36 m/s 伞降、
  2.45 m/s 倾斜落下均不触发断键；15/30/60 m/s 冲击均触发断键。该窗口是明确建模假设：
  接触力按 `m·Δv / max(dt, 0.03)` 折算，已写入 `04/06/12` 文档。
- 摩擦：默认静 0.3 / 动 0.24；12 m/s 侧躺滑行在 5.6 s 内停止（见场景 4 实测）。

## 3. 碰撞几何与求解器

- 每零件采样 27 点：沿局部 Z 的 `-hz / 0 / +hz` 三层，每层中心 + 8 个椭圆环点
  （由 `size=(x,y,z)` 得 rx/ry）；装配体取所有零件 `pos_local + sample`，点实体取质心单点。
  基准 5 件共 135 个采样点；落地接触点数实测：竖直落 9 点、20° 倾斜首触 1 点并沿环翻转、
  侧躺稳定 4–6 点。
- 接触检测在 ground 天体坐标系：对每个采样点算 `pw = pb + R·r_b`，`pen = r_surf - |pw|`；
  `pen ≥ -tolerance` 生成接触点，记录 body-frame 法向 `n_b`、切向基、法向接近速度 `vn0`、
  目标恢复速度（`vn0 < -0.5 m/s` 时 `-e·vn0`，否则 0）、穿透深度。
- 顺序冲量 PGS：16 次迭代，法向累积冲量非负钳制，有效质量
  `1/m + n·((I⁻¹(r×n))×r)`；切向二维累积冲量按库仑圆锥 `|jt| ≤ μ·jn` 钳制，
  低速滑移用静摩擦、否则动摩擦；每轮更新 `v_b += J/m`、`ω_b += I⁻¹(r×J)`，含 NaN 防护。
  位置修正只沿最深接触法向，按 `(maxpen - slop) × fraction` 平移，不产生人为载荷。
- 初始压紧仅在 `tick ≤ 1` 且未初始化、近发射台（clearance ≤ `clamp_capture_m` 且
  ≥ `-10×clamp_capture_m`）、COM 速度 ≤0.5 m/s、角速度 ≤0.2 rad/s 时触发：沿当地径向
  snap 到表面，保存 `clamp_pos/clamp_att`，置 tag `launch_clamp=true`、`in_ground_contact=true`、
  `landed=false`，**不发任何地面事件**。后续每 tick 保持位置/姿态/零速度，直至
  `thrust_n > weight × clamp_release_twr`（默认 1.02）才释放；释放当 tick 直接进入自由接触求解，
  不额外发接触事件，直到真实离开发出 `Liftoff`。

## 4. 事件语义与实测数据

### 4.1 事件类型

- `GroundContact`：每次新接触 episode（`had_support_phase=false`）发一次；data 含
  `body`、`impact_speed_m_s`、`normal_impact_speed_m_s`、`contact_count`、
  `max_normal_impulse_n_s`、`total_normal_impulse_n_s`、`crashed`、
  `speed_m_s`、`normal_impact_speed`、`radial_impact_speed_m_s`、`points[]`
  （`position_body_frame_m`、`normal_body_frame`、`penetration_m`、`normal_impulse_n_s`、
  `tangent_impulse_n_s`/`tangent_impulse_body_n_s`、`normal_approach_speed_m_s`）。
- `GroundImpact`：法向撞击 ≥ `impact_event_threshold_m_s`(0.6) 或 `crashed` 时作为
  `GroundContact` 的子事件（`causal_parent=contact_event.id`）发出，data 同接触事件。
- `Landed`：支撑稳定（≥3 点、线速度≤1、角速度≤0.35 连续 20 tick）时发一次；data 含
  `speed_m_s`、`angular_speed_rad_s`、`tilt_deg`（体轴 +Z / 实际上体 -Z 与当地 up 夹角）、
  `contact_count`、`altitude_m`、`body`。持续接触不重复发。
- `Liftoff`：支撑阶段后连续 `contact_release_ticks=3` 无接触才发；data 含 `body`、`speed_m_s`、
  `altitude_m`、`airborne_ticks`。
- 实体 tag 每 tick 更新：`in_ground_contact`（压紧或接触为 true）、`launch_clamp`（仅压紧期 true）、
  `crashed`（不可清除，残骸继承）。
- 实测事件示例（场景 2 轻着陆）：

```json
{"id": 1, "kind": "GroundContact", "entity": 1, "tick": 2, "source": "ground",
 "data": {"body": "Earth", "impact_speed_m_s": 0.9819961235944414,
          "normal_impact_speed_m_s": 0.9819961235944416, "contact_count": 9,
          "max_normal_impulse_n_s": 8738.538004836035,
          "total_normal_impulse_n_s": 8738.538004836035, "crashed": false,
          "points": [{"normal_body_frame": [0, 0, -1],
          "penetration_m": 0.009100901894271374, "normal_impulse_n_s": 8738.538004836035,
          "tangent_impulse_n_s": 2.350625890469045e-13,
          "normal_approach_speed_m_s": 0.9819961235944416}]}}
{"id": 2, "kind": "GroundImpact", "entity": 1, "tick": 2, "causal_parent": 1, "data": {…同上…}}
{"id": 3, "kind": "Landed", "entity": 1, "tick": 21,
 "data": {"speed_m_s": 7.872947557818708e-20, "angular_speed_rad_s": 1.5936872566168376e-20,
          "tilt_deg": 0.0, "contact_count": 9, "altitude_m": 4.862469025887549, "body": "Earth"}}
```

### 4.2 七类验收场景实测（release，`v3_ground_probe`）

| # | 场景 | 关键实测结果 |
|---|---|---|
| 1 | 发射台静置 2 s + 点火 | 静置 40 tick（2 s）：`pre_ground_events=[]`（无 GroundContact/GroundImpact/Landed/Liftoff），`launch_clamp=true`、`ground_contact=true`、`landed=false`、clearence≈0；点火后 80 tick：仅 1 次 `Liftoff`（tick 46，高度 4.93 m，速度 0.363 m/s），之后 4 s 高度 38.12 m、垂速 17.07 m/s，无其他地面事件 |
| 2 | 水平 0.98 m/s 轻着陆（0.04 m 高度自由落） | 首触 tick 2，法向撞击 0.982 m/s，1 次 GroundContact + 子 GroundImpact（9 点）；`min_ground_clearance=-0.002000 m`；接触后最大速度 0.0491 m/s（恢复系数 0.05 微弹）、最大离地 0 m；tick 21 发 1 次 `Landed`（tilt 0°、9 点）；无结构断裂，`crashed=false`，末速 4.1e-16 |
| 3 | 倾斜 20°、0.25 m 高度偏置落下 | 首触 1 个接触点（法向撞击 2.455 m/s，body 法向 `[0,-0.342,-0.940]`）；偏心翻倒最终侧躺：tick 109 发唯一 `Landed`（tilt=89.71°、角速度 6.1e-13、4 点），全程无结构断裂、`crashed=false`，`min_ground_clearance=-0.002000 m`；翻倒过程峰值速度 3.04 m/s |
| 4 | 侧躺 90°、12 m/s 水平滑行 | 落地稳定 6 接触点，tilt=90.0003°；摩擦将水平速度从 12 m/s 降至末速 4.45e-13 m/s（tick 112 已发 Landed），`min_ground_clearance=-0.002000 m`，无结构断裂、`crashed=false` |
| 5a | 15 m/s 竖直冲击 | 法向撞击 15.164 m/s → `crashed=true`；1 次 `StructuralBreakup`（断 2 关节、3 组件）、1 次 `ComponentSeparated`；2 个实体全部落稳：ground clearance 均 -0.002 m、末速 0、有限、landed=true、structure_failed=true |
| 5b | 30 m/s 竖直冲击 | 法向撞击 30.005 m/s → crash；1 次 StructuralBreakup、2 次 ComponentSeparated；3 个实体全部落稳：clearance -0.002 m、末速 0、有限、landed=true、structure_failed=true |
| 5c | 60 m/s 竖直冲击 | 法向撞击 58.021 m/s（18 接触点、max_normal_impulse 516315 N·s）→ crash；1 次 StructuralBreakup、2 次 ComponentSeparated；3 个实体全部落稳：clearance -0.002 m、末速 0、有限、landed=true、structure_failed=true |
| 6 | 降落伞展开缓降触地卸载 | 初始 clearance 0.20 m、速度 (-0.4,1.5,0) m/s，Stage1 展开伞；触地前 3 tick 伞 `loaded=true`；触地法向速度 2.359 m/s，接触期间及之后 `loaded` 始终 false（接触期 0 tick loaded）；无结构断裂；tick 24 发 `Landed`（tilt 1.42°、5 点）；landed 后最大向上速度 0.0050 m/s、最大离地 0 m，最终伞 `deployed=true, loaded=false` |

### 4.3 与结构、飞控、气动、伞的联动

- `crashed` 或 `structure_failed` 的实体：飞控 `control_authority=false`，错误/积分/摆角/RCS 归零且
  不再施加 TVC/RCS；推进域门控关闭，后续油门/点火命令 `thrust_n=0`（场景 5 测试断言）。
  飞控 `ground_locked` 在 rigid 模式只跟随物理夹具 tag `launch_clamp`；`allow_ground_rotation`
  保留旧语义仅影响 legacy 地面锁定（文档明确说明）。
- 结构断裂时由 `structure.rs` 按连通分量重建主残骸和新 `debris` 实体：继承质量/资源/姿态/速度
  （含 COM 平移），tags 继承并强制 `structure_failed=true`、`launch_clamp=false`、
  `in_ground_contact=false`，`landed=false`；残骸作为独立刚体继续参与 rigid 地面碰撞并最终落稳。
- 降落伞载荷：rigid 模式下当实体 `landed` 或 tag `in_ground_contact`/`launch_clamp` 为 true 时
  视为 grounded，跳过伞阻力；`Derived.parachutes[].loaded = deployed && !grounded`。
  实测触地前 loaded=true，触地后立即卸载且不被再次拉起。

### 4.4 结构载荷接入方式

`solve_and_apply` 把接触冲量换算的速度变化 `Δv` 经 `world.add_load_accel(id, Δv / max(dt, structural_load_duration_s))`
送入既有结构载荷累计器；`structure.rs` 按关节两侧质量 × 加速度 × `joint_load_factor` 与 `break_force` 比较。
默认 `dt=0.05` 时有效窗口为 0.05 s：15 m/s 冲击实测断键载荷加速度约 630.5 m/s²，30 m/s 约 1219.98 m/s²，
60 m/s 对应更大；0.98/2.36/2.45 m/s 低速着陆均低于断键阈值。未修改任何物理常数或关节强度；
该平滑窗口是数值接触载荷到结构载荷的显式工程假设（写入 `12_OpenItems.md`）。

## 5. Derived 新增地面字段（与协议一致）

- 顶层：`crashed`、`structure_failed`、`control_authority`、`ground_contact`、`ground_contact_count`、
  `launch_clamp`、`ground_clearance_m`（采样点真实最小带符号间隙，负值为穿透，稳态 -0.002 m）。
- `parachutes[]` 新增 `loaded`（bool）。
- 旧 `landed`、`clearance_m` 字段保留；`clearance_m` 仍是旧的 `altitude - 标称 contact_radius`
  口径（旋转/残骸时可能为负很多），精确接触分析请用 `ground_clearance_m`。
- 诊断 `Diag` 新增 `ground_contact_count`、`ground_clamped`、`ground_clearance_m`。

## 6. 测试与回归

- `crates/pcw-core/tests/v3_engine.rs`：12 项全过，覆盖上述 7 类场景、gimbal 几何/力矩、craft-serve 编辑与 50 件性能、legacy 确定性。
- `cargo test --workspace`：全工作区通过（含 v2 11 项、protocol、verify 等）。
- `pytest tools/pcwformats/tests`：35 passed（schema/uid/connection 校验、JNO 编译确定性、外部 JNO 语料兼容）。
- 旧场景回归：legacy 模型默认不变，`v2_engine::legacy_scenario_keeps_old_behaviour_and_clear_errors` 通过；
  基准 `new_benchmark.scenario.json` 因 rigid 压紧释放延迟 1 tick，30 s 高度为 1835.42 m（v2 1833.30 m），
  属物理/离散时序变化，非改常数。

<!-- v4-core-report:begin -->

# v4 核心地面刚体碰撞/HP/爆炸/残骸补充实测（`mvp_v4`）

- 来源：`tools/pcwformats/mvp_v4_report.py` 真实 headless 运行；默认三件套、25 m 高度 -45 m/s 径向撞击、rigid_body。
- 初始（step5）：高度 16.78 m，速度 47.32 m/s。
- 事件计数：`{'ComponentSeparated': 1, 'Explosion': 1, 'GroundContact': 3, 'GroundImpact': 3, 'Landed': 1, 'Liftoff': 1, 'PartDamaged': 4, 'PartDestroyed': 2, 'StructuralBreakup': 1}`。
- v4 模型参数：`damage_energy_per_hp_j=180`、`damage_min_impact_speed_m_s=1.0`（静止支撑接触不计损）、`explosion_energy_per_kg_j=2.0e7`、半径 `clamp(2*(E/1e6)^(1/3),0.5,500)` m、冲量 `6e-5*sqrt(2mE)` N·s、近场 dv 上限 30 m/s、链式上限 4。
- 实测 Explosion：tick=29，uid=1 tank_steel_kerolox，E=221619583377.3 J，radius=121.032 m，propellant=11080.979 kg，impulse=4204.94 N·s。
- PartDestroyed：tick=11 uid=2 engine_kerolox_liquid cause=ground_impact；tick=29 uid=1 tank_steel_kerolox cause=ground_impact
- 1800 tick 实体 1：mass=0.000 kg，speed=0.0000 m/s，alt=1.748 m，landed=False，存活零件 uid=[]。
- 1800 tick 实体 2：mass=522.447 kg，speed=0.0000 m/s，alt=1.448 m，landed=True，存活零件 uid=[0]。
- 结论：全毁组件成为零质量 inert 残骸且冻结；存活控制舱残骸受爆炸冲量后受重力落回并静止，无 NaN/光速钳制/静止接触累计损伤。
