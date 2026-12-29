# PCWEngine 核心引擎任务书 v3：真实地面碰撞、摆管数据与载具编辑服务

> 本文件交给「核心引擎 / 数据格式」agent。请先完整阅读本文件，再阅读 `agent_docs/01_core_engine.md`、`06_AIAgent_Protocol.md`、`05_Builder_DataModel.md`、相关代码、夹具和 `reports/core/**`。
> **v3 与 v2 文档冲突时，以本文件为准。** 实现方案、模块拆分、具体数值标定由你决定；但必须物理诚实、面向长期演进，不得靠修改物理常数或伪造数据通过验收。
> 你只做核心与核心侧协议，不修改 UI；UI 侧任务书是 `agent_docs/04_ui_layer_v3.md`。

---

## 0. 所有权与边界

你拥有并只允许修改：

- `crates/**`
- `tools/pcwformats/**`
- `fixtures/crafts/**`、`fixtures/jno/**`
- `scenarios/` 下新增场景（不要破坏旧场景语义）
- 协议与模型文档：`06_AIAgent_Protocol.md`、`05_Builder_DataModel.md`、`04_DomainModels.md`、`01_Architecture.md`、`12_OpenItems.md`、`docs/JNO_BRIDGE.md`
- `reports/core/**`
- `tools/pcwformats/tests/**`

绝对不要修改：

- `pcw_ui/**`、`docs/UI_DESIGN.md`、`reports/ui_redesign/**`、`requirements.txt`
- `README.md`、`HUMAN_TEST_GUIDE.md`
- `agent_docs/**`（本任务书只读）
- 用户 JNO 存档目录 `C:\Users\Administrator\AppData\LocalLow\Jundroo\SimpleRockets 2\UserData\CraftDesigns`（只读）
- 当前工作区里属于 UI agent 的未提交改动，不要回退或清理

环境：`D:\dev\cargo\bin\cargo.exe`；Python 用 `py`（`D:\app\Python312\python.exe`，3.12）。不新增第三方依赖，优先只用现有 `serde`/`serde_json`。

---

## 1. 当前基线：为什么必须改

当前工作区已有 v2 的未提交成果（多发动机、Stage 计划、TVC/RCS/气动飞控、压比尾焰数据、设计只读分析）。**保留这些成果，不要推倒重来。** 但用户指出现有三个必须由核心解决的问题：

1. **没有真实的地面对地碰撞引擎。**
   `crates/pcw-core/src/domain/ground.rs` 现在整箭只有一个标量 `contact_radius`，把质心硬贴到球面；只有法向反弹 + 切向摩擦，不计算接触点力臂与角冲量，不支撑倾斜、翻倒、多点接触、连续碰撞、部件损坏。首次接触无条件同时发 `GroundContact` + `GroundImpact`，所以待发静止状态也会在 T+0 出现“落地冲击”；`landed` 只看速度阈值，`crashed` 只写进事件数据没有后果。
2. **设计界面无法真正编辑载具。**
   v2 只有只读的 `CraftAnalysis` 和 `property_schema`；核心没有提供“增删零件、按接口吸附、移动零件、改属性、改 Stage 计划、撤销/重做、保存原生包”的服务。UI 绝不能自己改 JSON 后算质量。
3. **摆管的物理已存在，但视觉侧缺少可完全对齐的数据。**
   核心已输出 `Derived.engines[].gimbal_pitch_deg/gimbal_yaw_deg`，并已按 `r_mount × F` 计算 TVC 力矩；需要再暴露喷管偏转枢轴、偏转后的喷口位置与尾焰方向，确保 UI 的喷管动作和核心推力线是同一套几何，而不是 UI 各自猜。

另外，UI 的设计器/飞行器分离、直角浮窗、蓝环修正、喷管缩短与偏转视觉，都属于 UI 任务书，不在本文件中实现；你只需提供下面定义的协议与数据。

---

## 2. 真实地面碰撞引擎（必须重做 `ground` 域）

旧模式可保留为兼容路径；**新建的基准场景、默认首飞场景和 v3 测试必须启用新的多点刚体碰撞模式**。旧场景未启用新模式时保持原行为，避免旧测试回归。

### 2.1 碰撞几何

- 每个零件拥有简单、可解析的碰撞体，由零件几何/尺寸推导，例如圆柱、胶囊、圆台、凸包或球扫掠体；不是“整箭一个 `contact_radius` 点”。
- 碰撞体随零件在载具上的真实位置/姿态组合为刚体的碰撞形状集合；组合后能真实反映“发动机裙边先着地”“储罐侧翻着地”“返回舱大底着地”“降落伞舱侧面擦地”。
- 受碰撞的物体使用真实的刚体质量与**惯量张量**；惯量应由各零件质量分布/几何求得（至少是主轴对角张量；有完整张量更好）。不得继续用无物理意义的各向同性占位惯量导致翻倒行为失真。
- 地形仍可是参考球面；接触局部用切平面近似，地面法向 = 当地 Up。穿透深度用碰撞体与球面/局部平面的距离计算。

### 2.2 接触求解

必须同时满足：

- 多点接触：同一刚体可同时产生多个接触点（支持多边形/圆环上多个采样点）。
- 接触点速度为 `v + ω × r_i`；法向冲量 `j_n ≥ 0` 和库仑摩擦冲量 `|j_t| ≤ μ j_n` 都作用在接触点 `r_i` 上，并产生角速度变化 `Δω = I⁻¹ (r_i × J)`。
- 带恢复系数（金属/地面取小值，配置项，默认合理即可）、静摩擦/动摩擦、穿透深度位置修正与 slop，连续求解至收敛，静止时稳定不抖动、不“自行弹飞”。
- 迭代顺序冲量/PGS 或其他等价方法均可；需在报告中写明模型、参数、假设与误差。
- 倾斜落地时，偏心接触必须产生角冲量，允许翻倒、侧躺、滑动、二次碰撞；低速时最终稳定休息，高速时发生结构破坏。
- 离地判定：无支撑接触且法向分离，才触发 `Liftoff`；不要用地面的硬贴位置掩盖真实运动。

### 2.3 发射台压紧与初始接触

- 初始就静止在发射台上的载具进入“压紧/静置”状态：`t=0` 不得触发 `GroundContact` 或 `GroundImpact`，也不得因静止接触直接报 `Landed` 冲击类事件。
- 发射台有明确的压紧夹具/约束状态：点火后当轴向净推力足以离台（或明确的释放条件）时释放夹具并正常起飞；离台后回落必须走同一套真实碰撞。绝不能出现“待发时被当成落地冲击”。
- 夹具未释放时锁定姿态与位置；释放后不再有“地面旋转锁死”之类的飞控硬编码来代替碰撞。`allow_ground_rotation` 等旧配置的语义要写清楚，并与新碰撞状态一致。

### 2.4 事件语义（UI 会严格按此消费）

新增或修订以下事件 `data` 字段（旧字段若已有保持兼容，可新增）：

- `GroundContact`：一次新的接触开始时发一次。低速静置/初始压紧不发。`data` 至少包含：
  ```json
  {
    "body": "Earth",
    "impact_speed_m_s": 0.0,
    "normal_impact_speed_m_s": 0.0,
    "contact_count": 1,
    "max_normal_impulse_n_s": 0.0,
    "total_normal_impulse_n_s": 0.0,
    "crashed": false,
    "points": [
      {"position_body_frame_m": [0,0,0], "normal_body_frame": [0,1,0],
       "penetration_m": 0.0, "normal_impulse_n_s": 0.0, "tangent_impulse_n_s": 0.0}
    ]
  }
  ```
  `position_body_frame_m` 以质心为原点、箭体轴系为基准；`normal_body_frame` 为指向地面外的单位向量。
- `GroundImpact`：只在有实际冲击时发（法向接近速度超过小阈值，建议约 0.5–1.0 m/s；具体值写入文档），作为对应 `GroundContact` 的子事件，包含同样的 `points` 与 `crashed`、`impact_speed_m_s`。零速静置、初始压紧、正常滚动接触不应重复触发。
- `Landed`：只有在**持续稳定接触**后才发（例如线速度低于阈值、角速度低于阈值、连续若干 tick 有支撑接触；不要首次接触就置位），`data` 至少含 `speed_m_s`、`tilt_deg`、`body`。稳定侧躺也算稳定接触，但必须如实给出倾角，不要假称“竖直着陆”。
- `Liftoff`：只在先有接触/压紧、后真实离地时发。
- `StructuralBreakup` / `ComponentSeparated` 复用现有结构域事件。高速碰撞/硬着陆产生的接触冲量必须能通过现有的结构关节载荷/断裂系统造成真实后果：至少包括严重冲击下的结构断裂与部件分离；断裂后的子实体继续受重力和地面碰撞，不允许消失、穿地或失控产生 NaN。若现有结构域只看外力而不看接触冲量，需要把接触冲量/载荷接入。
- 撞毁/断裂的载具不得继续正常执行飞控姿态目标；失控、无推力或部件脱离后的物理要自洽。明确写出你在 `crashed`、指令舱是否损坏、发动机是否仍工作上的处理并加测试。
- 降落伞：落地/稳定接触后，伞衣对地/低速气流不得继续提供拉力；核心的伞阻力必须随相对风速衰减，落地后能自动泄气/卸载，不能让火箭被伞拖着滑行或再次拉飞。

### 2.5 验证场景（核心必须自测并写入 `reports/core/ground_collision.md`）

至少覆盖并在报告中贴真实输出：

1. 初始在发射台静置 2 s：无 `GroundContact` / `GroundImpact` / 假 `Landed`；点火后正常离台且只有正确的 `Liftoff`。
2. 水平姿态、0.5–1 m/s 轻着陆：弹跳极小，最终稳定接触并 `Landed`，无结构破坏。
3. 带倾斜角（如 15–25°）从低高度落下：出现偏心接触、角速度变化与翻倒/侧躺，最终稳定，不穿地、不抖动；事件含真实接触点与倾角。
4. 带水平速度在台面滑行：摩擦使速度衰减，必要时出现摩擦导致的转动；不能永远等速滑行。
5. 中高速冲击（如 15–30 m/s）与高速坠毁（如 50–100 m/s）：触发 `GroundImpact`、`crashed=true` 与至少一个结构断裂/部件分离事件；残骸最终可静止，不产生 NaN/爆炸数值。
6. 降落伞缓降触地：稳定着陆后伞阻力卸载，不被再次拉起。
7. 旧场景回归：未启用新碰撞模式的旧基准/测试结果不变；确定性回放 hash 不变或按约定更新并说明。

---

## 3. 摆管/喷口数据 v3（供 UI 视觉与核心物理完全对齐）

核心现有 TVC 计算保留。请复核并测试：

- 推力方向确实是“发动机绕摆管枢轴旋转后的喷管轴线反方向”，作用点是摆管枢轴（不是质心）；力矩 = `r_pivot × F`；摆角受限幅与速率限制；零推力/未点火时摆管不产生力矩。
- 把验证写入 `reports/core/flight_control.md` 或新报告：给出某一恒定摆角下理论 `r×F` 力矩与仿真输出的对比、摆角方向与产生的机体力矩方向是否一致。

在 `Derived.engines[]` 中每台发动机新增以下字段（缺省时可空，但新场景必须有）：

```json
{
  "gimbal_pivot_local_m": [0.0, -2.0, 0.0],
  "nozzle_exit_local_m": [0.0, -2.8, 0.0],
  "exhaust_dir_body": [0.0, -1.0, 0.0],
  "thrust_dir_body": [0.0, 1.0, 0.0]
}
```

- `gimbal_pivot_local_m` 与 `nozzle_exit_local_m`：**与 `CraftAnalysis.parts[].position_m` 相同的箭体局部坐标基准**（请在 `06_AIAgent_Protocol.md` 写清楚原点与轴约定），并随实际摆管偏转更新 `nozzle_exit_local_m`（喷口中心随喷管绕枢轴转动后的位置）。
- `thrust_dir_body`：偏转后的推力方向单位向量；`exhaust_dir_body`：偏转后的尾焰喷出方向单位向量（与推力方向相反）。
- 发动机未点火时仍返回零摆角下的静态值；UI 用这些数据绘制喷管节点与尾焰，不自己反推方向。
- 喷口出口半径仍为物理 `nozzle_exit_radius_m`，v3 **不要为了观感改大出口半径**；视觉喷管长度由 UI 自己缩短，核心不提供“假喷口”。

---

## 4. 载具编辑服务（设计器的唯一后端）

设计器绝不能自己改 JSON、自己算质量/推力/TWR/ΔV/Stage。核心提供独立的 JSON-Lines 服务，与运行时 `serve` 协议分开，不要往实时仿真协议里塞编辑命令。

### 4.1 启动方式

新增子命令（名字固定，UI 会按此启动）：

```text
pcw-headless craft-serve [--craft <path>] [--script <file.jsonl>]
```

- 使用 stdin/stdout 一行一个 JSON 请求/响应，UTF-8，无额外日志混入 stdout，错误返回 `ok:false` 而不是打印到 stdout。
- `--script` 可用于测试：顺序读取请求行、输出响应行后退出。
- 运行时 `serve` 保持不变；两者互不影响。

### 4.2 请求/响应统一信封

请求：

```json
{"id": 12, "op": "add_part", "...": "..."}
```

成功响应：

```json
{"id": 12, "ok": true, "revision": 7, "craft": {}, "analysis": {}, "validation": {"errors": [], "warnings": []}}
```

失败响应：

```json
{"id": 12, "ok": false, "revision": 7, "error": {"code": "node_occupied", "message": "..."}}
```

- 任何成功的修改操作都必须返回完整的更新后 `craft`（`pcw.craft/1` 对象）、完整 `CraftAnalysis`、`validation` 和递增 `revision`；UI 只渲染返回结果，不在本地重算。
- 失败不得改变 `revision`、不得改 `craft`、不得破坏撤销栈。
- 维护 `can_undo` / `can_redo` 状态，或允许 `get_state` 返回。

### 4.3 操作（op 名称固定）

- `open`：`{"path": "..."}` 或 `{"craft": {...}}`；返回载具、分析、校验；重置撤销栈。打开后自动做一次校验。
- `get_state`：返回当前 `craft`/`analysis`/`validation`/`revision`/`can_undo`/`can_redo`；无参数。
- `add_part`：`{"def": "fuel_tank_medium", "attach_to": {"uid": 4, "node": "bottom"}, "property_overrides": {...可选}}`。
  - 未给 `attach_to` 时作为根零件（仅允许一个根；已有根时拒绝，除非 UI 明确传 `as_root:true` 且旧根被替换等，默认严格）。
  - 核心必须依据目录中的接口节点自动计算零件位置与连接关系，分配稳定 `uid`，不得要求 UI 提供位置/质量。
- `move_part`：`{"uid": 7, "attach_to": {"uid": 4, "node": "bottom"}}`；把该零件及其子树整体移动并重新吸附；禁止形成环、禁止非法接口、禁止把零件挂到自身子树。
- `remove_part`：`{"uid": 7, "cascade": false}`；默认有子零件则拒绝（`has_children`），`cascade:true` 时删除子树；不能删到没有根（若规则允许空载具，请明确说明）。
- `set_property`：`{"uid": 4, "key": "fill", "value": 0.8}`；严格按 `property_schema` 校验类型/范围/可编辑性；不可编辑属性拒绝。
- `set_stage_plan`：`{"stage_plan": [...]}`；按 v2 规范 `stage_plan` 数组校验并保存；动作引用的零件必须存在；返回分析（分级湿重、ΔV 等）。
- `undo` / `redo`：无参数；返回完整状态；栈上限至少 100 步。
- `save` / `save_as`：`{"path": "..."}`；原子写入原生 `pcw.craft/1`（临时文件 + rename），不写 JNO XML。`save` 无路径时沿用上次路径；无路径且无历史路径则报错。
- `close` / `quit`：退出服务（可选 `close` 不需要）。

**JNO 导入不放进 `craft-serve`。** UI 通过现有 `tools/pcwformats` 的 JNO→原生包 CLI 转换后，把返回的 native package 交给 `craft-serve` 的 `open`。你需要在 `tools/pcwformats` 保证这个 CLI 可用、输出到 stdout 或文件，并写清楚命令；不要要求 Rust 核心解析 XML。

### 4.4 数据模型改动（保持向后兼容）

- `pcw.craft/1` 新增可选 `connections`（或等价结构，名字请写入 `05_Builder_DataModel.md` 并保持以后稳定），表达零件间的连接关系：父 uid、父节点、子 uid、子节点、连接类型。新保存的载具必须带连接关系；旧夹具没有时继续由旧逻辑构建，JNO 导入器为栈式连接生成它。
- `part_catalog` 每个零件定义新增接口节点列表 `attachment_nodes[]`：至少包含节点 id（如 `top`、`bottom`，未来可有径向/表面节点）、在零件局部坐标的位置、法向、接口半径、接口类型/可接受的子件。UI 用它在 3D 中画吸附点，核心用它算放置位置。
- `CraftAnalysis.parts[]` 增补每个零件的 `attach_parent`、`attach_node`（根为 null），以及可选的 `attach_children`；保留现有质量/位置字段。
- 发动机零件在目录中已有 `nozzle_exit_radius_m` 等字段；不要为了 UI 改其物理值。
- 旧运行时 `serve` 加载新保存的载具时，`CraftAnalysis` 必须与 `craft-serve` 返回的完全一致（同一套核心编译/分析路径）。

### 4.5 必须的测试与报告

新增核心测试（例如 `crates/pcw-core/tests/v3_*.rs`），并在 `reports/core/craft_edit_service.md` 记录真实命令与结果：

- 打开 `fixtures/crafts/new.pcwcraft.json`；`add_part` 在 `fuel_tank_medium` 下挂一个合法零件后，总质量/零件数/分析一致；非法接口、占用节点、环、删有子件、删根都被拒绝且 `revision` 不变。
- `set_property(fill)` 修改后 `CraftAnalysis` 的推进剂质量/湿重/Δv 改变且可复现；不可编辑键被拒绝。
- `move_part` 重排后连接关系与位置正确；`undo`/`redo` 完全恢复；`save` 后再 `open` 的包与分析一致。
- `set_stage_plan` 修改级顺序/动作后，运行时 `stage_plan` 查询和实际激活行为一致。
- 对 `__new__.xml` 经 `tools/pcwformats` 转出的原生包，执行一次增删改存再交给运行时 `serve`，确认能正常首飞且质量一致。
- 50 个零件规模下编辑操作响应保持在交互可接受范围（给出实测毫秒数）。

---

## 5. 验收与交付

1. `cargo test --workspace`、`tools/pcwformats` 测试全部通过；新增测试覆盖第 2.5、3、4.5 节。
2. 更新 `06_AIAgent_Protocol.md`、`05_Builder_DataModel.md`、`04_DomainModels.md`、`12_OpenItems.md`，写清：
   - 新碰撞模型、参数、事件字段、`crashed`/断裂/飞控失能的语义；
   - 摆管新增字段与坐标系；
   - `craft-serve` 协议、`connections`/`attachment_nodes` 结构与 JNO CLI 命令。
3. 报告写入 `reports/core/ground_collision.md`、`reports/core/craft_edit_service.md`，更新受影响的 `benchmark.*` / `flight_control.md`；所有数字必须来自实际运行，不要从旧报告复制未重跑的数据。
4. 保持与 UI 解耦：不修改 `pcw_ui/**`。完成后汇报：改动摘要、运行过的命令及真实结果、新增协议字段、已知限制与需要 UI 配合的点。
5. 不要 git commit / push，除非用户明确要求；保留工作区供用户审查。