# PCWEngine 核心引擎任务书 v4（MVP）：参数化三部件、真实质心/摆管、HP 与爆炸、地球轨迹与无强制干预

> 本文件交给「核心引擎 / 数据格式」agent。请先完整阅读本文件，再阅读 `agent_docs/03_core_engine_v3.md`（v3 背景）、`agent_docs/06_ui_layer_v4.md` 第 2 节「v4 共享接口冻结」，以及当前 `crates/**`、`tools/pcwformats/**`、`docs/06_AIAgent_Protocol.md`、`05_Builder_DataModel.md`、`04_DomainModels.md`、`reports/core/**`。
> **v4 与 v3 或更早文档冲突时，一律以本文件为准。** 架构必须保持为通用火箭模拟器；本轮只是交付 MVP 的第一个闭环，不得为了 MVP 写死不可扩展的三件套。乘员、降落伞、旧五件套、JNO 适配器等**保留为遗留代码，不能删除，不暴露为 MVP 新建设计的可选件**。
> 你与 UI agent 并行工作。第 2 节的字段名/操作名/事件名是冻结接口，不能单方面改名；确需新增字段可以追加，并在最终汇报中列出。
> 物理诚实优先：不靠修改重力、放大推力、降低安全阈值或伪造数据过验收；合理的 MVP 简化必须写明假设与适用范围。

---

## 0. 所有权与边界

你拥有并只允许修改：

- `crates/**`
- `tools/pcwformats/**`
- `fixtures/crafts/**`、`fixtures/jno/**`
- `scenarios/` 下新增或更新与 v4 MVP 相关的场景
- `06_AIAgent_Protocol.md`、`05_Builder_DataModel.md`、`04_DomainModels.md`、`01_Architecture.md`、`12_OpenItems.md`、`docs/JNO_BRIDGE.md`
- `reports/core/**`、`tools/pcwformats/tests/**`

绝对不要修改：

- `pcw_ui/**`、`docs/UI_DESIGN.md`、`reports/ui_redesign/**`、`requirements.txt`
- `agent_docs/**`（只读）
- `README.md`、`HUMAN_TEST_GUIDE.md`
- 用户 JNO 存档目录 `C:\Users\Administrator\AppData\LocalLow\Jundroo\SimpleRockets 2\UserData\CraftDesigns`（只读）
- 工作区中 UI agent 的未提交改动，不要回退或清理

环境：Rust 用 `D:\dev\cargo\bin\cargo.exe`；Python 用 `py`（`D:\app\Python312\python.exe`，3.12.8）。优先只用现有依赖（`serde`/`serde_json` 等）。

**当前工作区基线**：v3 的核心/UI 改动尚大量未提交（`crates/pcw-core/src/craft_edit.rs`、`domain/ground.rs`、`domain/flight_control.rs`、`stage.rs`、`pcw_ui/design`、`pcw_ui/flight`、`reports/ui_redesign/v3` 等）。在其上做 v4 增量/重构，不要 git reset、不要删除 v3 成果、不要 commit/push（除非用户明确要求）。

---

## 1. 本轮目标与明确不做

### 1.1 MVP 必须打通的闭环

1. 单窗口 UI 里新建载具：一个无人控制器为根，储罐、发动机按节点绑定；控制器和储罐是参数化圆台，发动机是固定基座 + 可摆动下部。
2. 设计器修改圆台尺寸/加注/发动机参数（尤其摆管限幅与喷管长度），核心返回几何、质量、质心、惯量、推力、Isp、Δv、HP。
3. 飞行：真实质心随推进剂消耗变化；摆管绕枢轴偏转，推力按 `r_pivot - r_com` 产生力矩；控制舱陀螺仪只提供少量姿态力矩；主要姿态变化来自摆管。
4. 地面多点碰撞：按零件映射接触冲量与 HP 损伤；储罐破裂爆炸、残骸继续物理落地；UI 能收到真实事件。
5. 系统不再干预玩家操作：触地、`Landed`、全局 `crashed` 等不得自动关发动机、锁姿态或复位；只有物理上失效/推进剂耗尽/玩家命令才改变控制。
6. 地球：保留/完善地球物理；提供飞行器轨迹/轨道数据给 UI 的行星视图；至少能看到亚轨道抛物线/回落。

### 1.2 本轮明确不做

- 太阳系其他行星、复杂轨道机动、N 体。
- 储罐内部压力/增压/多资源独立储箱/配平/晃荡/沸腾；煤油+液氧视为单一预混资源。
- 乘员、降落伞、分离环、RCS 消耗推进剂、涂装编辑器；但旧代码保留，未来可重新接入。
- 自由雕刻发动机外形；发动机只能由有限参数生成外观。
- 全链条热化学/流体爆破仿真；爆炸用物理上写明的等效能量/冲量模型与链式上限。
- 自动着陆/自动入轨/自动驾驶/自动分级/自动时间倍率。

---

## 2. v4 共享接口冻结（UI 并行开发依赖此节，必须严格实现）

### 2.1 统一坐标（重要，修复正负号/左右相反问题）

- **v4 对外协议、`CraftAnalysis` 几何、引擎数据、原生载具新字段统一采用 craft-local 右手系：**
  - `+X` = 右 / 当地东
  - `+Y` = 上（发射台上鼻锥朝 `+Y`）
  - `+Z` = 后 / 当地南（North = `-Z`，East = `+X`）
- 方位角 `az`：自北顺时针；`az=0` 对应 `(0,0,-1)`，`az=90°` 对应 `(1,0,0)`。
- 俯仰角 `el`：从水平向上，`+90°` 为 `(0,1,0)`。目标方向向量：
  `dir = (cos(el)·sin(az), sin(el), -cos(el)·cos(az))`。
- 零件几何中心字段 `position_local_m` 以**根控制舱几何中心**为原点（craft-local，不是质心，不是世界坐标）。上下接口沿 `+Y/-Y`：顶面中心 `(0, +height_m/2, 0)`，底面 `(0, -height_m/2, 0)`。
- 核心内部可继续使用任何内部力学坐标，但只在最外层协议边界转换一次；不得让 UI 再做轴交换。旧字段若保留，必须写清兼容语义并在 v4 文档标明“legacy”。新 UI 只读 v4 字段。
- `Derived.position_frame_m` 必须是**当前瞬时质心的世界/场景坐标**；`Derived.com_local_m` 是质心在 craft-local 中的位置；`Derived.attitude` 为 craft-local 到当地 ENU 的姿态四元数。

### 2.2 部件模板与目录（`part_catalog` / `craft-serve catalog`）

新增 3 个 MVP 参数化零件模板（旧 `capsule_mk2`、`parachute_canister`、`fuel_tank_medium`、`engine_chem_m2`、`crew_member` 等保留但 `mvp_visible=false`）：

| def | 类别 | 说明 |
|---|---|---|
| `ctrl_uncrewed` | `controller` | 无人控制舱：钢制空壳 + 固定航电/陀螺仪/计算机；载具根节点 |
| `tank_steel_kerolox` | `tank` | 钢制储罐：预混煤油/液氧单资源；圆台参数可调 |
| `engine_kerolox_liquid` | `engine` | 煤油/液氧液体发动机：固定基座 + 可摆动下部；参数生成外观 |

目录每个零件对象至少包含（在现有字段上追加/调整）：

```json
{
  "id": "tank_steel_kerolox",
  "name": "钢制煤油/液氧储罐",
  "kind": "tank",
  "mvp_visible": true,
  "shape": {
    "r_bottom_m": 1.0, "r_top_m": 1.0, "height_m": 3.5,
    "r_min_m": 0.2, "r_max_m": 5.0,
    "height_min_m": 0.4, "height_max_m": 20.0
  },
  "attachment_nodes": [
    {"id": "top", "kind": "axial", "local_position_m": [0.0, 1.75, 0.0],
     "normal": [0.0, 1.0, 0.0], "radius_m": 1.0},
    {"id": "bottom", "kind": "axial", "local_position_m": [0.0, -1.75, 0.0],
     "normal": [0.0, -1.0, 0.0], "radius_m": 1.0}
  ],
  "property_schema": [
    {"key": "fill", "label": "加注比例", "group": "推进", "kind": "float",
     "unit": "", "value": 1.0, "editable": true, "advanced": false,
     "min": 0.0, "max": 1.0, "step": 0.05}
  ]
}
```

- `ctrl_uncrewed`：默认 `r_bottom_m=r_top_m=1.0, height_m=2.9`（可调）；最小 `r=0.15, height=0.30`；其 `shape` 同样给出范围。`property_schema` 至少包含 `color`（v4 可只读或可编辑字符串，UI MVP 暂不重点暴露）。
- `engine_kerolox_liquid`：不给自由 `shape` 手柄；`shape` 可以是只读的生成结果或 `editable:false`。`property_schema` 至少暴露可编辑的 `max_gimbal_deg`（默认 8，范围 0–15）、`nozzle_length_m`（默认约 0.78，范围 0.30–2.00）；可追加 `gimbal_rate_deg_s`、`exit_radius_m`、`vacuum_thrust_n`、`vacuum_isp_s`、`min_throttle` 等，按 `editable` 标记由 UI 自动生成表单。不得给出可随意捏喷管外形的几何 operands。目录需包含 `base_height_m`、`pivot_offset_m`、`nozzle_exit_radius_m` 等生成外观/对齐所需参数。
- 旧零件的目录对象保留，但 `mvp_visible:false`；JNO 导入仍可用。
- 目录查询继续用 `Query::PartCatalog`，同时 `craft-serve` 必须提供 `catalog` op（见 2.5）。

### 2.3 原生载具新字段与分析结果

- `craft.parts[]`（或等价 placements + parts 结构，最终结构写进 `05_Builder_DataModel.md`）每个零件包含：`uid`（稳定整数）、`def`、`kind`、`position_local_m`（几何中心，craft-local）、`r_bottom_m`、`r_top_m`、`height_m`（engines 可为生成值/只读）、`color`（默认 hex 色或调色板索引，预留字段）。
- `craft.connections[]`：`parent_uid`、`parent_node`、`child_uid`、`child_node`、`kind`。**新 MVP 根必须是 `controller` 类零件**（默认 `ctrl_uncrewed`）；储罐/发动机通过节点挂接；MVP 默认轴向节点 `top`/`bottom`。
- **连接处半径不要求相等**：允许不同半径上下对接，不报错；连接承载面积/关节按较小端面计算；`CraftAnalysis.validation.warnings` 可给非阻断的 `interface_radius_mismatch`。不生成适配环。
- `CraftAnalysis` 顶层增补：`com_local_m`、`inertia_local_kg_m2`（3×3）、`total_mass_kg`、`dry_mass_kg`、`wet_mass_kg`（保留旧字段），`parts[]` 至少包含：
  `uid, def, name, kind, mvp_visible, position_local_m, r_bottom_m, r_top_m, height_m, attach_parent, attach_node, dry_mass_kg, propellant_mass_kg, propellant_capacity_kg, wet_mass_kg, hp, max_hp, destroyed, color`；发动机额外含 `engine_geometry`（见 2.6）。
- **质量/几何模型（核心唯一事实源）**：
  - 圆台体积 \(V=\frac{\pi h}{3}(r_b^2+r_b r_t+r_t^2)\)；内腔半径扣壁厚、内高扣端盖后算推进剂容量。
  - 储罐：钢密度约 7850 kg/m³，许用应力约 120 MPa，设计压力约 0.30 MPa；侧壁 \(t=\max(2.5\mathrm{mm}, p r_{max}/\sigma)\)，端盖 \(1.5t\)，附件质量系数约 10%；最小 `r=0.20m, h=0.40m`。煤油/液氧预混密度可取约 1015 kg/m³（在报告中写明并保持可配置）；`fill` 0–1。
  - 控制舱：钢壳侧壁最小约 2.0 mm、端盖约 3.0 mm、加强件约 10%；固定航电设备质量约 45 kg（陀螺仪/计算机/电源），最小尺寸保证能容纳内部设备（约 `r>=0.15m, h>=0.30m`）；大外壳质量随表面积而非体积爆炸式增长。
  - 这些默认数值可在物理自洽范围内微调，但必须写进报告和目录/文档；UI 不写死。
- 旧场景/旧夹具继续可加载；如果旧零件不在新 craft-local 坐标里，边界层做一次转换，不改旧测试语义。

### 2.4 质量、质心、惯量与姿态/摆管

- 每个物理步（至少每次快照）根据剩余的零件干重 + 剩余推进剂重新计算：总质量、`com_local_m`、`inertia_local_kg_m2`。推进剂消耗后质心会变化，必须真实反映。
- 火箭绕**瞬时质心**转动；推力作用在发动机万向节枢轴，力矩为 `r_pivot_from_com × F`。不得把发动机推力当作过质心；不得用过期质心。
- 控制器内置陀螺仪/反作用轮只提供较小的姿态力矩（具体 N·m 由你标定并在报告写明，应明显小于满推力摆管力矩），不消耗推进剂（MVP 简化并明确写入 `12_OpenItems.md`）。
- 输入：`Space` / `activate_next_stage` 点火下一级；`send_input.throttle` 0–1；姿态键/双环/`set_attitude_target` 仍按 v2/v3 语义，但 v4 的方位角/俯仰定义统一按 2.1 的 craft-local 坐标系。
- **`Derived.engines[]` 每台发动机必须包含**：
  `uid, active, throttle, thrust_n, mass_flow_kg_s, chamber_pressure_pa, exit_pressure_pa, ambient_pressure_pa, area_ratio, exit_radius_m, exit_velocity_m_s, design_altitude_m, propellant_kind, gimbal_pitch_deg, gimbal_yaw_deg, gimbal_saturated, gimbal_pivot_local_m, nozzle_exit_local_m, thrust_dir_local, exhaust_dir_local`。
  - `gimbal_pivot_local_m` / `nozzle_exit_local_m`：craft-local（根控制舱中心原点），`nozzle_exit_local_m` 是当前摆管后的喷口中心。
  - `thrust_dir_local` / `exhaust_dir_local`：单位向量；后者为尾焰喷出方向（与推力反向）；UI 用它画尾焰，不再自己猜方向。
- 引擎几何/功率模型：
  - 固定基座含推力架、万向节座、涡轮泵等；摆动下部含燃烧室+钟形喷管，绕枢轴旋转。
  - **喷管长度 `nozzle_length_m` 必须同时影响外观生成、干重和性能**：在喉部/出口半径固定时，扩张半角 \(\alpha=\arctan((r_e-r_t)/L)\)，喷流发散效率 \(\eta_{div}\approx(1+\cos\alpha)/2\)；有效真空推力/Isp 按该效率折算（或等价物理模型，报告中写清公式），喷管质量随其表面积/长度增加；过短/过长进入目录允许范围并给校验警告。出口半径/喉部/面积比决定压比，不要混淆为“长度直接改面积比”。
  - 改变 `max_gimbal_deg`、`nozzle_length_m` 等参数后，`CraftAnalysis`/`Derived` 的几何、质量、Isp、推力与 HP 必须立刻同步。

### 2.5 `craft-serve` v4（设计器唯一后端，含 `catalog`）

`pcw-headless craft-serve [--craft <path>] [--script <file.jsonl>]` 继续是 JSON-Lines stdio 服务；v3 的信封、撤销栈、`save/save_as` 原子写入保持。v4 固定新增/调整以下 op（响应仍为 `{id, ok, revision, craft?, analysis?, validation?, can_undo?, can_redo?}` 或 `{id, ok:false, revision, error:{code,message}}`）：

- `catalog`：无参数；返回 `{ok:true, catalog:{parts:[目录对象...]}}`。UI 启动/新建时调用；**不再用 `serve --script` 作为目录来源**。
- `new`：`{"op":"new", "controller":"ctrl_uncrewed"}`；创建以该控制器为根的默认载具（uid 0，参数取目录默认值），返回完整状态；`revision` 从 0/1 起。
- `open` / `get_state`：同 v3；打开旧载具也必须可用。
- `add_part`：`{"def":"tank_steel_kerolox", "attach_to":{"uid":0,"node":"bottom"}, "geometry":{"r_bottom_m":0.9,"r_top_m":1.0,"height_m":3.0}?, "property_overrides":{...}?}`。`geometry` 仅对 controller/tank 有效；省略取默认/父接口半径；成功返回完整 `craft`、`analysis`、`validation`。若当前无根且 `def` 为 controller 可作为根；否则必须有合法父节点。
- `set_geometry`：`{"uid":2,"r_bottom_m":...,"r_top_m":...,"height_m":...}` 支持任意子集；仅对 controller/tank；对 engine 返回 `not_parametric`；超最小/最大值返回 `invalid_geometry` 且不改状态；半径不匹配连接不是错误。
- `move_part` / `remove_part` / `set_property` / `set_stage_plan` / `undo` / `redo` / `save` / `save_as`：同 v3 风格，返回完整状态；`set_property` 必须支持 `fill`、`max_gimbal_deg`、`nozzle_length_m` 及目录中标 `editable:true` 的属性，并让分析结果一致更新。
- 任何成功修改都递增 `revision`；失败不改 `revision`/`craft`/撤销栈。`analysis` 必须与运行时 `serve` 加载同一 craft 后得到的分析一致。
- JNO 导入仍由 `tools/pcwformats` CLI 转换为原生包，再交给 UI `open` 传入 `craft-serve`；Rust 核心不解析 XML。

### 2.6 事件、HP、地面碰撞与“禁止过度干预”

**HP/爆炸**（与 v3 多点碰撞对接）：

- 每个部件有 `hp/max_hp`；接触点冲量按 `part_uid` 归属，按部件强度/能量折算损伤，同时把接触载荷传给结构关节；关节断裂沿用 `StructuralBreakup`/`ComponentSeparated`。
- 储罐 `hp<=0` 且仍含推进剂时触发**一次** `Explosion`：按剩余推进剂质量与选定有效能量系数算爆炸能量，对附近部件/残骸施加径向冲量、二次损伤；限制连锁次数/最小间隔，不能无限递归或产生 NaN。残骸作为独立刚体继续受重力/地面碰撞并最终落稳。
- 控制舱 HP 归零才失去控制权限；发动机 HP 归零失去推力；不要用全局 `crashed` 一刀切。若保留旧 `crashed` 字段，仅作事件/信息，不再自动关闭推进或飞控。
- 事件名与 `data` 新增字段（追加到现有事件）：
  - `PartDamaged`：`{uid, def, hp, max_hp, damage, cause}`。
  - `PartDestroyed`：`{uid, def, cause, position_local_m}`。
  - `Explosion`：`{uid, def, position_local_m, radius_m, propellant_mass_kg, energy_j, blast_impulse_n_s}`。
  - `GroundContact` / `GroundImpact` 的 `data.points[]` 每项增加 `part_uid` 和 `position_local_m`（craft-local）；旧 `position_body_frame_m` 可保留作 legacy alias。
- `Derived` 增补：`com_local_m`、`parts:[{uid,hp,max_hp,destroyed,alive}]`；顶层 `control_authority` 由存活且连接的控制舱决定。`Derived.engines[].active` 只由玩家/分级命令、推进剂、发动机完好、供料连接决定；结构断裂导致供料断开时自然失效。

**禁止过度干预（硬要求，必须删除/改掉现有逻辑）**：

- 触地、`GroundContact`、`Landed`、`crashed`、`structure_failed` 都不得自动把 `throttle` 置 0、把发动机点火状态改为关机、强制姿态锁死或自动复位/自动切换 Stage。
- 现有 `domain/propulsion.rs` 与 `flight_control.rs` 中“`crashed || structure_failed` 就禁用推进/飞控”的逻辑必须改为按部件 HP/连接能力判断；现有 `on_ground && !allow_ground_rotation` 的姿态锁死在新 v4 模式中关闭/不生效，触地姿态只由真实接触力矩决定。
- 发射台夹具只作用于起飞前：初始压紧、无假 `GroundContact/GroundImpact/Landed`，达到离台条件释放；回落不自动重夹。
- 自动系统只保留数值安全边界（NaN、极端速度、穿地修正、爆炸/连锁上限）；不得自动改变玩家控制意图。
- 必须新增核心测试：完整火箭落在发射台/地面且发动机在燃烧时，触地后只要发动机完好、供料连通、油门>0 仍继续产生推力；关闭只会在推进剂耗尽、发动机 HP 0、供料断开或玩家命令时发生。

### 2.7 地球与 `trajectory` 查询

- 保留并完善地球物理（半径约 6371000 m、标准引力参数、现有大气/重力）；不引入其他行星。
- 新增查询 `Query::Trajectory`（JSON 名称 `trajectory`）：请求 `{"query":"trajectory","entity":1,"history_seconds":600}`；结果至少：
```json
{
  "body": "Earth",
  "earth_radius_m": 6371000.0,
  "mu_m3_s2": 398600441800000.0,
  "frame": "eci",
  "position_eci_m": [0,0,0],
  "velocity_eci_m_s": [0,0,0],
  "altitude_m": 0.0,
  "speed_m_s": 0.0,
  "apoapsis_altitude_m": 0.0,
  "periapsis_altitude_m": 0.0,
  "history": [{"t_rel_s": 0.0, "position_eci_m": [0,0,0]}],
  "predicted": [{"t_rel_s": 0.0, "position_eci_m": [0,0,0]}]
}
```
- `history` 必须返回最近一段轨迹（按固定采样间隔，至少覆盖本次飞行的上升/回落弧线）；`predicted` 返回从当前状态外推的弹道/轨道采样（可用同一物理积分或二体近似，在报告中写明模型；至少覆盖到再入/落地或一个完整周期，数据量合理）。UI 不计算轨道力学，只按地球半径归一化绘制。
- 地球物理需支持亚轨道抛物线/回落，并允许未来多级/更大载具尝试入轨；不要求当前默认载具一定能入轨。

---

## 3. 实现与回归要求

1. 旧乘员/降落伞/五件套/JNO/旧场景继续编译、加载、测试通过；旧测试若因坐标/协议升级需更新，必须保留等价覆盖并在报告说明。
2. `cargo test --workspace`、`tools/pcwformats` 测试通过；新增 v4 核心测试（建议 `crates/pcw-core/tests/v4_*.rs`）覆盖：
   - 圆台体积/钢壳干重/最小尺寸/加注质量/质心/惯量；
   - 参数化三件套 `new/add_part/set_geometry/set_property/undo/save/open` 与 `catalog`；半径不匹配允许；engine `set_geometry` 拒绝；旧载具可打开；运行时分析与 craft-serve 一致；
   - 煤油耗质心移动后摆管力矩用新质心；
   - 喷管长度改变后几何/质量/有效 Isp 改变且方向自洽；
   - 地面碰撞→HP 损伤→储罐爆炸→残骸落地；控制舱/发动机独立失效；同场景无自动发动机熄火/姿态锁死；
   - `trajectory` 返回有限、单调时间的历史与预测采样，亚轨道最高点/回落合理。
3. 报告写入 `reports/core/`：`mvp_v4.md`（或分主题报告）、更新 `benchmark.*`、`flight_control.md`、`ground_collision.md`、`craft_edit_service.md`；所有数字来自实际运行。
4. 更新协议与数据模型文档，尤其写清：统一坐标、新零件/字段、`craft-serve` op、事件、`trajectory`、移除自动干预的语义。
5. 不修改 `pcw_ui/**`；不 commit/push。最终汇报：改动摘要、真实测试命令与结果、冻结接口是否全部实现、遗留/需 UI 配合点。