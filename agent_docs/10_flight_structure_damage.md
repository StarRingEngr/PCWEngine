# PCWEngine v7 任务书 A：飞行结构断裂、多集合体刚体与碰撞、360° 蓝环、损伤叠加层

> 主送：本工程唯一执行 agent（同时完成本工程涉及的核心层与 UI 层）。
> 基准：提交 `e951e0b`（v6 UI 交互修复完成、工作区干净）。
> 前置决策：用户已确认断裂仅采用**方案 A**（零件 HP 归零/爆炸/强撞击摧毁零件 → 断开相邻连接），未来再做连接受力/连接 HP 的复杂方案 B。断裂后的子集合体采用**物理 B 档**（完整 6 自由度刚体 + 重力/气动阻力/地面碰撞，无控制权），预留未来 C 档控制切换接口。
> 配套后续任务书：`11_real_planet_celestial.md`（真实 3D 星球/真实比例轨迹）、`12_debug_infinite_fuel.md`（调试无限燃料）。本文件只做 A 工程，不顺手改星球/调试模式。

---

## 0. 单 agent 双栈执行，但核心/UI 必须松耦合（铁律）

本工程由一个 agent 完成核心和 UI，是为了让协议和表现一次对齐；**不是允许把两层揉在一起**。必须遵守：

1. **核心可独立运行**：`crates/**` 不得依赖 Qt、PySide6、Python、`pcw_ui/**` 文件或 UI 文案。核心单元/集成测试必须能在无 UI 环境运行。
2. **UI 不复制物理**：`pcw_ui/**` 不得实现断裂判定、连通分量计算、碰撞求解、刚体积分、损伤分配、质量/质心/惯量重算。UI 只能消费核心 `Derived`、事件流、查询结果。
3. **只走协议**：核心↔UI 只通过既有 `pcw-protocol` JSON/JSONL 命令、查询、事件通知和 `Derived` 字段通信。禁止 UI 读取 Rust 内存、共享内部结构、解析核心源码常量当业务逻辑。
4. **先定协议再各自实现**：先在本文件列出的契约基础上落地 `crates/pcw-protocol`/`pcw-core` 的 serde 结构和 `pcw-headless` 转发；再做核心；再改 `MockCraftServeClient / MockFlightRuntime` 与 UI。Mock 只是 UI 测试替身，证据必须区分 Mock 与真实核心，禁止把 Mock 输出当真实联调结果。
5. **旧字段兼容**：`Derived` 已有顶层字段、`parts[]`、`assemblies[]`、`events[]` 保持向后兼容；新字段用可选/带默认值 serde，避免旧夹具直接崩。
6. **允许修改范围**：`crates/pcw-core/**`、`crates/pcw-headless/**`、`crates/pcw-protocol/**`（仅本工程所需）、`pcw_ui/**`、`fixtures/**`（仅新增/必要测试夹具）、`docs/UI_DESIGN.md`、`docs/CORE_PROTOCOL.md`（如存在）、`reports/structural_v7/**`。禁止把临时调试 UI 写进核心，禁止提交/推送 git（除非用户另行明确要求）。

---

## 1. 目标与语义

1. **损伤可见性**：受损零件默认保持原色，不在 3D 上直接染红；用户打开“损伤叠加层”按钮/快捷键后才显示零件损伤颜色、描边和 HP 标签。左键点击任意存活零件（无论叠加层是否开启）弹出/打开详细数据查看。
2. **断裂**：方案 A——只有零件被摧毁（`hp <= 0` / `PartDestroyed`）时，删除该零件及其所有相邻连接边，剩余连接图按连通分量拆成多个集合体。当前不实现连接边独立 HP/受力超载断裂。
3. **多集合体物理**：所有存活集合体（主集合体 + 新断出的子集合体）均是独立 6 自由度刚体；子集合体无控制权。
4. **集合体几何碰撞**：不同 `assembly_id` 的集合体之间、集合体与地面/发射台之间做几何碰撞；同一集合体内部零件不自碰撞。
5. **控制权**：一个载具存档中只允许一个主控制器（当前设计主控 `primary_controller_uid`）。控制权永远属于包含该主控制器的存活集合体；其他集合体无控制权。主控零件被摧毁时，当前载具无控制集合体（`controlled_assembly_id = null`），所有集合体无控制；未来 C 档再支持切换控制。
6. **360° 蓝色姿态环**：蓝色垂直环无极 360° 连续拖动，越过天顶/天底后进入另一侧，橙色水平环立即按新方位翻转方向；蓝环不得卡在 ±90° 或跳回。

---

## 2. 协议与数据契约（先落地）

### 2.1 连接边运行态

设计期 `craft.connections` 保留原结构。飞行运行态在核心内部维护每条边的存活状态，并在 `Derived` 暴露只读投影：

`Derived.connections[]`（新增，可选，保证 JSON 可序列化）：

```json
{
  "edge_id": "0.bottom->1.top",
  "parent_uid": 0, "parent_node": "bottom",
  "child_uid": 1, "child_node": "top",
  "alive": true,
  "reason_broken": null
}
```

- `alive=false` 的边在后续 tick 不参与连通性；`reason_broken` 可取 `"part_destroyed"`/`"impact"`/`"explosion"` 等。
- 运行态断边不写回设计文件；重置飞行/重新开始使用原始设计图。

### 2.2 集合体 `Derived.assemblies[]`

在既有字段基础上新增/明确以下字段（旧字段保留）：

```json
{
  "id": 0,
  "primary": true,
  "controlled": true,
  "alive": true,
  "part_uids": [0, 1, 2],
  "controller_uids": [0],
  "control_capable": true,
  "mass_kg": 5717.4,
  "dry_mass_kg": 1354.4,
  "inertia_local_kg_m2": [ ... 3x3 或 3 分量，二选一但文档写死 ],
  "com_local_m": [0.0, -2.368, 0.0],
  "position_frame_m": [ ... ],
  "velocity_frame_m_s": [ ... ],
  "attitude": [w, x, y, z],
  "angular_velocity_body_rad_s": [x, y, z],
  "on_ground": false,
  "min_altitude_m": 2.6
}
```

- `id` 在一个飞行运行态内单调递增且不复用；拆分后含主控的存活分量保持或沿用主集合体 id（建议继续保持 `0`），新分量分配新 id。
- `controlled = true` 只对包含存活的 `primary_controller_uid` 的集合体成立；至多一个。
- `Derived.parts[]` 每个零件新增 `assembly_id`（存活时）和 `destroyed` 语义：被摧毁零件仍保留一条 `destroyed:true, hp:0, assembly_id:null` 记录用于 HP 面板/历史，但**不属于任何 `assemblies[].part_uids`，不可被拾取，不参与物理**。
- `Derived.debug` 预留字段由任务书 C 负责，本工程不实现调试模式。

### 2.3 事件契约

新增/沿用事件（`event.rs` 已定义常量，必须真正发射并写明 payload）：

1. `PartDamaged`、`PartDestroyed`：沿用现有字段（`uid/hp/max_hp/damage/cause/assembly_id` 等），补充 `assembly_id`。
2. `StructuralBreakup`：一次零件摧毁导致集合体拆出多于一个存活分量时发一条：

```json
{
  "uid": 0,
  "tick": 123,
  "source_assembly_id": 0,
  "removed_part_uid": 1,
  "removed_assembly_id": 0,
  "components": [
    {"assembly_id": 0, "primary": true, "controlled": true, "part_uids": [0]},
    {"assembly_id": 3, "primary": false, "controlled": false, "part_uids": [2]}
  ],
  "edges_broken": [
    {"parent_uid": 0, "parent_node": "bottom", "child_uid": 1, "child_node": "top"},
    {"parent_uid": 1, "parent_node": "bottom", "child_uid": 2, "child_node": "top"}
  ],
  "cause": "part_destroyed"
}
```

3. `ComponentSeparated`：每个新拆出的非主分量发一条（`assembly_id/from_assembly_id/part_uids/removed_part_uid/cause`），便于 UI/事件流逐条展示。
4. `AssemblyCollision`（新增常量，例如 `"AssemblyCollision"`）：集合体与集合体/地面发生有效碰撞时发出；payload 至少 `a_assembly_id, b_assembly_id`（地面用 `null`/`"ground"`）、`a_uid, b_uid`（可空）、`relative_speed_mps`、`impulse_n_s`、`point_frame_m`、`damage_hp`。每对接触每 tick 限流，避免刷屏。

所有事件的 `data` 必须带稳定数值；事件流文本由 UI 生成，核心只给数据/简短英文 message。

### 2.4 控制协议

- `set_throttle`、`activate_next_stage`、`set_attitude_target` 等命令默认作用于 `controlled_assembly_id`；没有 controlled 集合体时核心应返回明确错误或忽略并记录原因，不得偷偷作用到无控碎片。
- 子集合体即使含发动机/控制舱，也忽略油门/姿态/分级指令，不点火、不消耗燃料、不自动开伞；保留其资源字段供未来 C 档使用。
- 预留字段 `can_take_control`（或 `control_capable`）在 `assemblies[]` 中体现；本工程不提供切换命令，不摆“切换控制”按钮。

---

## 3. 核心实现（crates/pcw-core、pcw-headless、pcw-protocol）

### 3.1 损伤与方案 A 断裂

- 在核心统一损伤入口（现有 `simulation.rs` 主载具/自由集合体损伤路径）处理 `PartDestroyed`：
  1. 标记零件 `destroyed`、`hp=0`，从物理部件/几何体中移除；
  2. 断开与该零件相连的所有连接边；
  3. 以剩余存活零件和存活边计算连通分量（使用/扩展现有 `Assembly::components()`/`subset()`，不要在别处复制算法）；
  4. 每个分量生成独立 `Assembly`（重算质量、干重、质心、惯量、发动机/资源映射）；
  5. 含 `primary_controller_uid` 的存活分量保留 `id` 和控制权；其他分量分配新 id，`controlled=false`；
  6. 发射 `PartDestroyed`（如需保留顺序）→ `StructuralBreakup`（如拆分）→ 每个新分量 `ComponentSeparated`。
- 一个多连接零件被摧毁时一次性拆除所有相邻边，不能留下悬空 parent/child 引用。
- 所有损伤来源（触地、爆炸、集合体碰撞）走同一入口，避免只修一条路径。

### 3.2 方案 B 多集合体 6-DOF 刚体

- 主集合体与所有子集合体都进入统一刚体积分路径：位置、速度（惯性系/当前 frame）、姿态四元数、体角速度、质量、质心、惯量张量、重力、气动阻力、地面/发射台碰撞。不得继续把子集合体写成“只受重力的点/轻量占位物”。
- **断裂瞬间守恒**：
  - 新分量位置由父刚体姿态/质心与分量质心偏移严格变换得到；
  - 线速度 `v_com = v_parent + ω_parent × r_offset`；
  - 角速度初始继承父体 `ω_parent`（不在断裂瞬间注入额外冲量/能量）；
  - 所有存活分量总动量、总角动量与父体去掉被毁零件后的值一致（测试容差按双精度相对误差 `1e-6` 或写明更严格）。
- **气动阻力**：每个集合体按自身存活零件的外形/质量计算等效参考面积/阻力系数（至少用零件尺寸推导出合理确定值，文档写清算法；不要给所有碎片硬编码同一面积）；保证地面/低空碎片会减速下落，高空有可测阻力。
- **无控制约束**：子集合体 `throttle` 命令无效，发动机状态强制不产生推力（或推力为 0），姿态控制力矩为 0，RCS/TVC 不工作，推进剂不消耗，降落伞不自动展开；但 `parts` HP、资源量、位置/姿态继续更新。
- **主控失效**：主控零件被摧毁后 `controlled_assembly_id=null`；原主集合体残留仍按无控刚体继续模拟；HUD 显示“无控制 / 控制器已摧毁”，不伪造姿态目标。
- 自由集合体（设计期就未连接主集合体的零件）同样升级到 B 档刚体（不再使用旧轻量占位逻辑）；发射首帧位置/姿态与设计一致。

### 3.3 集合体几何碰撞

利用零件本身是简单几何体的条件，做可控、确定性的几何碰撞，不做任意三角网格碰撞：

- **碰撞基元**：每个零件由核心根据其几何参数生成本地凸体（推荐：圆台/圆柱用上下两个 8–12 边正多边形环构成的凸包，或经测试稳定的凸体近似；发动机含喷管段；允许用 2–3 段组合）。必须写入 `CollisionShape` 文档/代码注释，禁止 UI 自己生成碰撞形状。
- **广相**：每个集合体维护世界 AABB / bounding sphere；只对不同 `assembly_id` 的集合体做 broad-phase 配对；同集合体内零件不互碰。
- **窄相**：不同集合体零件凸体对做 GJK/SAT 或等价的凸体碰撞检测，产生接触点/法线/穿透深度；实现接触流形与顺序冲量求解（法向恢复系数 + 库仑摩擦），固定子步长与迭代次数，保证可重复。
- **静态碰撞**：地面球面（用 frame 半径/高度，沿用现有地面模型并统一到同一碰撞路径）、发射台圆柱/台面；主集合体与子集合体都不能穿透地面。
- **伤害与事件**：碰撞相对速度/冲量超过阈值时按现有 `damage_energy_per_hp_j` 类似比例分配 HP 损伤；HP 归零走 3.1 断裂流程；发射 `AssemblyCollision`。避免重复计伤/一帧多杀；每对接触有去抖/冷却。
- **性能目标**：在目标机器（i5-12500H / RTX3050 4GB / 16GB）上，典型 3 件载具裂成 ≤ 4 个集合体、总零件 ≤ 12 时，核心物理 step 仍能维持 60 Hz 实时（记录实测 ms/tick）；超过上限时应有明确降级日志（不得静默变慢/卡死）。
- 地面/发射台旧有测试必须继续通过；旧 `ground: rigid_body` 语义不退化。

### 3.4 核心测试（必须可无 UI 运行）

- 方案 A 断边：链式 `ctrl-tank-engine` 摧毁 tank → ctrl/engine 分属两个集合体，所有 tank 相邻边 `alive=false`；无悬空引用；`StructuralBreakup/ComponentSeparated` payload 完整；再摧毁 ctrl → `controlled_assembly_id=null`，两分量均无控。
- 动量/角动量/质心/惯量：人为给父体平动+旋转，摧毁中间柄状零件（或直接调用裂变函数）后检查各分量的世界 COM 位置/速度、总线性动量、总角动量守恒；误差在容差内。
- 6-DOF：碎片有角速度时姿态随时间旋转、不会瞬间冻结；高空气动阻力产生减速；触地后停稳/反弹/损伤符合设置；碎片无推力、无控制力矩、燃料不减少。
- 碰撞：两个子集合体对撞后分离/动量守恒；地面/发射台不穿透；同集合体零件不互相碰撞；碰撞伤害只分配一次；`AssemblyCollision` 有合理限流。
- 确定性：同一初始状态 + 同 dt + 同 seed 两次运行结果 bit/数值一致（按现有确定性约定）。
- 性能日志：记录 60Hz step 耗时。

---

## 4. UI 实现（pcw_ui/**）

### 4.1 蓝色姿态环 360° 无极调整（P0）

改动 `pcw_ui/render/attitude_gizmo.py` 与 `pcw_ui/v4/flight_page.py`（以及旧 `pcw_ui/flight/controller.py` 若仍被测试/入口使用，必须同步或删除旧路径引用）：

- `drag_blue` 不再把仰角钳到 `[-90,90]` 后在 `s<0` 时硬跳 ±90；改为维护展开的垂直大圆角 `θ`（可无限累积），由 `θ` 和当前方位生成方向向量，再通过方向向量求 `(az, el)`。
- 穿过天顶/天底：
  - 方向向量连续变化；
  - 方位角在极点后翻转 `180°`（`az_new = (az_old + 180) % 360`）；
  - 仰角连续过渡（如 +90 → 递减到另一侧 0；-90 → 另一侧 0），不卡死、不产生 NaN；
  - 橙色水平环和其手柄方向在下一帧立即按新方位重绘（同一帧提交后可见）。
- 命中/绘制覆盖完整蓝环（前弧 + 后弧），不因背面不可见而丢失可拖区域；极点附近不抖动、不瞬移；释放提交给核心的 `set_attitude_target` 使用最终归一化 `(az, el)`，核心返回后 UI 以回读为准。
- 保留橙色环既有 360° 连续方位拖动；不允许蓝环拖动改变相机或触发镜头/聚焦变化。
- 测试：
  - 绕蓝环 16 个角度（含 0/45/85/90/95/135/180/225/265/270/275/315）拖动：方向向量连续单位长度、无 NaN、步长单调；
  - 过 90° 与 270° 各一次：`el` 连续下降/上升，`az` 正确翻 180°，橙色环 `heading` 立即翻转；
  - 连续绕 > 720° 多圈仍连续（不跳回起点）；
  - 极点附近极点退化的 `az` 保持有定义（沿用最后有效方位/约定），核心目标与屏幕标记一致；
  - 真实窗口截图：过极点前后各一张，橙色环方向确实换到另一侧。

### 4.2 损伤叠加层 + 左键点击查看零件详情（P0）

- **移除自动染色**：`flight_page.py::_update_hp_colors_refresh()` 不再按 hp 比例给零件染红/染色；正常 3D 外观保持中性。已摧毁零件继续从 3D 物理场景移除（v6 已完成，保持）。
- **损伤叠加层**：
  - 新增开关按钮（飞行页顶栏/浮窗/设置里皆可，但必须可达），Slot `toggleDamageOverlay()` + 快捷键（选不与现有冲突的，如 `F6`），状态持久化到 UI settings，默认 **关闭**；
  - 开启时：仅对存活零件叠加损伤显示（建议受损程度轮廓/半透明覆盖 + 短标签 `HP 73%` / 状态），保留正常材质本体；已摧毁零件不显示，仅 HP 面板保留记录；
  - 叠加层绘制在 3D 场景空间，随相机/集合体变换（不是 2D 卡片）；颜色/图例自解释（绿/黄/红或单色 + 百分比），不靠永久满屏染色；
  - 若同时存在集合体碎片，叠加层同样只作用于存活零件；不把 UI 染色写回核心。
- **左键点击零件详情**：
  - 飞行视图左键射线拾取/屏幕映射命中当前渲染零件（需要覆盖主集合体和所有子集合体；被毁零件不可拾取；旋转/缩放后命中正确）；
  - 点击后在单一窗口内显示/打开一个小型详情浮层或固定面板（不弹第二窗口）：名称、uid、所属 `assembly_id`、HP/max、损伤百分比、状态（正常/受损/毁坏）、质量/当前推进剂（若核心给出）、连接边（parent/child 节点与 alive 状态）、是否可控/无控；
  - 点击无控件不改变控制权、不切换相机锁定对象；点击空白关闭详情；叠加层关闭时点击仍能查看详情；
  - 点击/悬停反馈选中描边（可由 overlay 画，不永久染色）；拖拽相机/旋转环时不得误触详情。
- 说明：损坏/爆炸视觉仍沿用真实事件驱动的局部火球/烟尘/碎片（v5 已有）；不使用全屏遮罩，也不伪造火花。

### 4.3 多集合体渲染与飞行 HUD

- `Scene3D`/飞行桥接从 `Derived.assemblies[]` + `Derived.parts[].assembly_id` 构建场景：每个存活集合体按自己的 `position_frame_m/velocity/attitude` 和零件本地布局渲染；不再假设只有一个箭体；碎片位置/姿态每帧更新。
- 渲染剔除已毁零件；不要保留失效 plume/环/高亮附着在碎片上；发动机尾焰/姿态环只绑定 `controlled` 集合体；无控碎片若有发动机也不显示燃烧尾焰（核心无推力）。
- 控权失效（主控被毁）时：隐藏姿态环和姿态目标、HUD 顶栏显示“无控制 / 主控制器已毁”，禁止发送油门/姿态命令；保留已有物理显示。
- 相机/拾取：默认仍锁定 controlled 集合体质心；无 controlled 时锁定最大存活集合体或最后主集合体（写清并保持稳定），左键拾取碎片不影响控制权。
- 事件流显示 `PartDamaged/PartDestroyed/StructuralBreakup/ComponentSeparated/AssemblyCollision` 的真实数值与集合体标识；HP/装配体列表显示主/自由/碎片（id、零件数、质量、是否控制中、是否落地）；不把碎片质量/Δv 并入主 HUD。
- 保持直角极简、单顶层窗口、所有浮窗可打开；更新 `docs/UI_DESIGN.md` 对应章节。

---

## 5. 验收与证据（真实优先）

必须同时满足：

1. `cargo test -p pcw-core`（或仓库既有核心测试命令）全部通过；新增核心测试覆盖第 3.4 节。
2. `pytest pcw_ui/tests -q` 全部通过；新增/更新测试覆盖蓝环 360°、损伤叠加层默认关闭/开启、点击零件详情、多个集合体场景重建、无红染、控权失效。
3. **真实核心真实窗口**证据（Mock 结果不得冒充实核）：
   - 一个真实核心场景（例如高冲击触地/碰撞摧毁中间储罐）触发 `PartDestroyed → StructuralBreakup`：截图显示多个独立集合体在物理上分开并继续下落/翻滚，事件流显示拆分明细；记录各集合体 COM/速度/角速度/质量与守恒检查 JSON；
   - 两个碎片/主集合体碰撞截图 + `AssemblyCollision` 记录（如物理上能稳定构造）；
   - 损伤叠加层关闭 vs 开启截图（关闭时零件原色；开启时着色/HP 标签）；点击零件详情浮层截图（含主集合体与碎片各一次）；
   - 蓝环过极点前后截图/轨迹 JSON：橙色环方向翻转，核心回读 az/el 一致；
   - 真实核心 10 轮切页/退出无新增 QML 警告/异常（沿用现有窗口稳定性检查）。
4. 证据目录：`reports/structural_v7/`（`README.md`、JSON 数值、pytest/cargo 日志、`screenshots/`；截图可被 `.gitignore` 忽略但本地必须存在）。每条证据明确标注 `real_core` / `mock_adapter`，不得混用。

---

## 6. 明确不做（避免范围膨胀）

- 不做连接边独立 HP / 受力超载断裂（方案 B，后续）；本工程只在零件被毁时断边。
- 不做控制权切换 UI/命令（C 档；只预留 `controlled/controller_uids/control_capable` 字段与单一主控语义）。
- 不做任意三角网格碰撞、软体/柔性结构、断裂面网格生成、可变形零件。
- 不做真实 3D 星球/真实比例轨道（任务书 B）与调试无限燃料（任务书 C）。
- 不修改 JNO 素材/不照搬其资源；不新增第二顶层窗口。

---

## 7. 交付物

- 核心/协议/headless/UI 代码改动 + 新测试；
- 必要时新增真实场景夹具（如 `fixtures/scenarios/...`）并说明来源；
- `docs/UI_DESIGN.md`（及核心/协议文档）更新；
- `reports/structural_v7/README.md` 与证据；
- 向用户汇报：修改摘要、真实验证结果、未完成/已知限制、性能数据、哪些是 Mock 证据。
