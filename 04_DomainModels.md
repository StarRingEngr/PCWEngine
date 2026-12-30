# 04 域模型与扩展接口

## 原则
- 初始从简，保留扩展；同一作用域不并行跑多套算法。
- 未明确处参考 KSP/Juno 成熟方案。
- 前沿推进/理论后置，按论文填充，接口预留。

## 域清单（初版）
- 轨道：N 体/受摄二体，可配高阶积分。
- 大气/再入：气动、热流、阻力、升力，参数化模型。
- 海洋：水面浮力、波浪简化、航行体阻力。
- 地面：地形碰撞、着陆、车辆简化。
- 推进：化学、电推、NTP、Z-pinch、FFRE（待定义）。
- 热：传导/辐射简化，事件驱动。
- 结构：刚体组合、连接约束、断裂事件。

## 扩展接口
- 模型插件接口：输入状态/环境，输出导数/事件，带精度等级与步长需求声明。
- 模型元数据：精度等级、验证基准引用、作者/来源。
- 插件隔离：初版进程内可插拔，后续可进程隔离。

## 推进模型深度
- 初版：参数化性能模型（推力/比冲/热功率随工况）。
- 后置：多物理耦合模型（按论文）。
- FFRE：待定义，接口预留。

## 耦合
- 分域按需加载，边界条件耦合；不在同一作用域跑多套算法。

## v2 核心域模型实现摘要（2026-12-28）

- **固定域顺序**：`flight_control → propulsion → orbit → atmosphere → ocean → ground → thermal → structure`；
  同 tick 先执行 Stage 动作/发动机激活，再推进与飞控。
- **推进（化学喷嘴/多发动机）**：满油门等熵面积-马赫关系求出口马赫/静压/温度/速度，`mdot=thrust_vac/(Isp_vac·g0)`，
  `Ae=π r_exit²`，`F(p_a)=mdot·v_e+(p_e−p_a)Ae`；节流时腔压/流量按节流缩放（保留 min_throttle 与响应时间常数）；
  多发动机逐台 active/摆角/推力/质量流率，共享推进剂按各 mdot 分摊；旧无喷嘴规格退化为海平面=真空推力、无摆管。
  大气压力 `p(h)=p0 exp(−h/H)`（h≥top 为 0，h≤0 为 p0）；设计高度 `p_a(h_design)=p_e`（默认 2800 m）。
- **飞控**：`flight_control` 域配置启用；姿态误差最短弧，PD+I 输出 `τ_des=Kp e+Ki∫e−Kd ω`（误差限幅/积分钳幅/地面锁定）；
  TVC 摆角限幅/限速/作动器滞后按推力权限分配 pitch/yaw，RCS 补足剩余三轴力矩并饱和限制；刚体欧拉方程含陀螺项，
  惯量随质量/资源分布更新；键盘杆量按最大目标角速率推进目标四元数、松杆保持。
- **气动（`aero_model="full"`）**：扣除大气速度的相对来流求攻角/侧滑/动压；逐件几何压心 CP/法向力/轴向阻力在 CP
  施加力与绕质心力矩（CP 在质心后稳定、在前失稳），动压相关气动阻尼；真空/低密度趋零；降落伞阻力
  `F_d=0.5ρv_rel²CdA` 作用于质心。旧 `"legacy"` 模型保持旧质心阻力/升力行为。
- **Stage 状态机**：`stage_plan` 为数组，顺序动作点火/关机/开伞，`jettison` 预留显式跳过；无 plan 场景旧逻辑兼容。
- 详细公式、参数表与实测数据见 `reports/core/{benchmark.md,engine_nozzle.md,flight_control.md}` 与 `06_AIAgent_Protocol.md`。
---

## v3 域模型实现摘要（2026-12-29）

- **地面刚体碰撞（`domain/ground.rs`）**：`collision_model="rigid_body"` 新增多点采样刚体接触
  （每零件 27 点：z=-hz/0/+hz 三层、每层中心+8 环点；装配按各件 `pos_local+sample`，点实体单点）。
  ground 天体坐标下检测穿透 `pen=r_surf-|pb+R·r_b|`，顺序冲量 PGS 16 次迭代（法向非负钳制、
  库仑二维切向摩擦圆锥静/动摩擦切换、完整惯量有效质量、NaN 防护），位置修正仅沿最深法向
  消去到 `contact_slop_m`；载荷经 `Δv/max(dt,structural_load_duration_s)` 送入结构域。默认 legacy 逐行保留。
  参数默认与质量预算见 `06_AIAgent_Protocol.md` 与 `reports/core/ground_collision.md`。
- **发射台压紧**：初始 tick 近台低速捕捉，静置不产生地面事件；推力超过当地重量×1.02 释放；释放后真实接触
  直到 `Liftoff`（连续 3 tick 无接触）。`allow_ground_rotation` 在 rigid 模式只影响 legacy 锁定语义，
  飞控 `ground_locked` 跟随 `launch_clamp` tag。
- **稳定着陆/冲击/断裂**：新接触 episode 发 `GroundContact`，法向撞击≥0.6 m/s 或 crash 发子 `GroundImpact`；
  ≥3 接触点且线速度≤1 m/s、角速度≤0.35 rad/s 连续 20 tick 发 `Landed`（带真实 `tilt_deg`）；
  撞击≥12 m/s 置 `crashed` tag（可被实体 tag `crash_speed` 覆盖）；结构断裂残骸继承 tag 并强制
  `structure_failed=true`、失能（飞控/推进不再输出），作为独立刚体继续落稳。
- **摆管/喷口几何**：`propulsion::gimbal_dir` 统一旋转 `R_x(pitch)·R_y(yaw)`，`Derived.engines[]` 输出
  `gimbal_pivot_local_m/nozzle_exit_local_m/thrust_dir_body/exhaust_dir_body`；零推力/未点火返回静态几何
  且无力矩；实测 +5° pitch 力矩/角加速度与 `r×F`/`I⁻¹τdt` 吻合（误差 1.1e-6 rad/s）。
- **降落伞卸载**：rigid 模式下接地（`landed || in_ground_contact || launch_clamp`）跳过伞阻力，
  `Derived.parachutes[].loaded=deployed&&!grounded`；触地后不被重新拉起。
- 详细参数/事件/实测见 `06_AIAgent_Protocol.md`、`reports/core/{ground_collision.md,flight_control.md,benchmark.md,engine_nozzle.md}`。

---

## v4 域模型补充（地面 HP/爆炸/残骸、无自动干预、推进/飞控、地球与轨迹）

### 1. 地面碰撞/HP/爆炸/残骸
- v4 MVP 允许 `rigid_body` 多接触点碰撞并启用部件 HP/损伤/爆炸（仅当装配中存在 `mvp_visible` 部件；旧夹具保持 v3 兼容行为）。`GroundContact.points[]` 暴露 `part_uid/part_def/position_local_m`（+legacy `position_body_frame_m`）、法向/切向冲量、法向接近速度、穿透量。
- 损伤：单次接触法向冲量对应的 `0.5·J_n·v_n0` / `damage_energy_per_hp_j`（默认 180 J/HP）转为 HP 伤害；仅当法向接近速度 > `damage_min_impact_speed_m_s`（默认 1.0 m/s）才计损，避免静止支撑/单步重力接触累计损伤。超过 HP 发 `PartDamaged`→`PartDestroyed`；destroyed 部件质量归零并从供料/控制权限中剔除。
- 储罐爆炸：储罐（或带资源容量部件）destroyed 且剩余推进剂 >1e-6 kg 时发 `Explosion`；**实际采用参数**：`explosion_energy_per_kg_j=2.0e7 J/kg`（剩余推进剂），`E=remaining_prop*2e7`，`radius_m=clamp(2*(E/1e6)^(1/3),0.5,500)`，`blast_impulse_n_s=6e-5*sqrt(2*m*E)`，近场对其它实体/零件施加径向冲量（等效 dv 上限 30 m/s）与衰减二次伤害（0.35·max_hp·falloff）；链式爆炸上限 4 次/实体、间隔 2 tick，队列 guard 256 防环。
- 全毁/结构断裂：`structure.rs` 对 destroyed 端点强制断关节；存活连通分量成为独立实体（继承原实体 id 的为最重分量，其余新 id）；仅含零质量（全毁）部件的连通分量不生成自由刚体；当整个实体所有部件均 destroyed 时标记 `inert_debris=true`、速度/角速度清零并冻结，不参与 orbit/ground 求解（避免零质量除零、NaN、光速钳制或穿地）。
- 实测（25 m/-45 m/s）：PartDamaged 4、PartDestroyed 2（engine/tank）、Explosion 1（E=2.216e11 J，r=121.03 m，J=4204.94 N·s）、ComponentSeparated/StructuralBreakup 各1；幸存控制舱残骸（522.447 kg，hp≈292.2）受重力落稳 `landed=true/speed=0`；全毁组件 inert 冻结；无 SpeedLimitClamped、无反复静止接触损伤。

### 2. 自动干预移除与飞控/推进职责
- 触地、`Landed`、`crashed`、`structure_failed` 不再被 ground/propulsion/flight_control 用作关发动机、锁姿态、关控制或复位条件；发射台夹具仅在首次飞行前（未 liftoff 的接地阶段）捕获/释放，释放后不再重新捕获。
- 推进：每发动机关联自身 HP/存活、与供料 tank 的 joints BFS 连通性、stage gate（有 stage_plan 时由点火事件打开）及玩家油门；v4 无 stage gate 时不做隐式关车；destroyed 发动机关闭并清推力。默认三件套喷管模型含外部压力项，海平面全推力 91.28 kN、真空 187.57 kN；喷管长度同时改变质量、外观、`eta_div`、有效 Isp/推力与方向/枢轴/喷口输出。
- 飞控：v4 controller-only 权限（MVP 无存活且连接 controller → `control_authority=false`）；TVC 按发动机枢轴 `pos_local+pivot_offset` 的 `r_pivot_from_com × F` 产生力矩（每步用实时 COM 力臂）；RCS/陀螺力矩上限限制为 body 轴 `(600,600,300) N·m`（不耗推进剂假设，显著小于满 8° 摆管力矩 ~1539 N·m 实测）；`actuators.rcs_torque_body_nm/tvc_torque_body_nm` 输出实际力矩；`crashed/structure_failed/Landed` 不改姿态目标/不切推力，仅 `control_authority` 反映控制舱状态。
- 质量/惯量：每步由 builder 按剩余推进剂刷新装配质量、COM、惯量；摆管力臂按瞬时 COM；实测 30 s 飞行（fill=0.55）高度增益 1243.42 m、速度 94.93 m/s、质量 7755.18→5905.91 kg、COM y -3.13360→-3.11281 m、最大姿态误差 2.66°、倾斜后 1.06°、TVC 最大 1538.85 N·m、RCS 最大 45.11 N·m。

### 3. 轨迹与地球物理
- 地球：`R=6371000 m`，`mu=3.986004418e14 m³/s²`；trajectory 查询提供 ECI 位置/速度、高度/速度、二体轨道根数（apo/peri/ecc/半长轴/周期）与 0.25 s 采样历史（cap 24000/实体，`history_seconds` 过滤）；预测采用两体 RK4、撞地表截断并抽稀 ≤241 点；历史/预测时间严格递增。
- 实测亚轨道（fill=0.5，5 km 高、径向 500 m/s，80 s）：alt=13707.51 m、speed=282.04 m/s、apo=17777.69 m、peri=-6371000 m、ecc≈1.0、semi_major=3194388.85 m、period=1796.77 s；history len=321、predicted len=36、全部有限且单调。地球自转/扁率等扰动仍由 scenario orbit 域处理，trajectory 作为行星视图查询接口保持轻量两体模型。
