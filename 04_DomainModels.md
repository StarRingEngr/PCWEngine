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
