# PCWEngine 核心 v5 任务书：多集合体、几何联动与 UI 数据契约

> 主送：核心执行 agent。
> 配套：`agent_docs/08_ui_layer_v5.md`（UI v5 主任务书）。
> 范围：保留现有核心物理、轨道、推进、飞控与旧接口；新增“连接分量＝集合体”的多集合体编辑/发射能力，修正节点占用语义，补齐 `set_geometry` 自动调整尺寸和目录属性 schema。**不改 `pcw_ui/**`、`docs/UI_DESIGN.md`、`agent_docs/**`**。
> 不要执行 `git commit` / `git push`；不要删除旧测试和旧接口。

---

## 0. 术语与总规则

- **零件**：载具中的一个实体，具有 uid、def、位置和属性。
- **连接**：零件 `parent` / `parent_node` / `attach_node` 表示的有向连接边。
- **集合体（assembly）**：按连接关系求出的一个连通分量。一个零件也可以单独构成集合体。
- **主集合体**：包含主指令舱（`primary_uid` 指向的零件）的集合体；只有主集合体响应油门、姿态、分级等控制。
- **自由集合体**：不包含主指令舱的其他连通分量；它们和主集合体是彼此独立的刚体。
- 一个载具在编辑器中可以同时存在主集合体和任意数量的自由集合体；没有连接的零件是独立的自由集合体，不强制吸附到主箭体。
- 发射时：**所有集合体都参与发射**。主集合体走现有完整动力学；自由集合体各自成为独立对象，不允许偷偷合并到主箭体质量里。

---

## 1. 多集合体编辑模型（必须）

### 1.1 存储与兼容

- 保留现有 `craft.parts[]` 和 `parent` / `parent_node` / `attach_node` 字段；不引入第二套并行部件树。
- 允许 `parent = null` 的零件多于一个：其中 `primary_uid` 指向的零件必须是 `ctrl_uncrewed` 主指令舱；其余 `parent = null` 的零件是自由集合体的根。
- 建议在 craft 顶层增加可选字段 `primary_uid`（整数）；旧文件缺省时按现有规则取“主指令舱根节点”，并写回保存文件。`replace_root=true` 时更新 `primary_uid` 为新根。
- `normalize_craft` / 校验规则放宽：
  - 仍要求存在一个合法的主指令舱作为主集合体根；
  - 其他 `parent = null` 的零件不再报 `root_exists` / `invalid_controller`；
  - 仍校验 parent 存在、无环、节点兼容、位置有限。
- `CraftAnalysis` 和编辑状态返回新增：
  ```json
  "primary_uid": 0,
  "assemblies": [
    {
      "id": 0,
      "part_uids": [0, 1, 2],
      "part_count": 3,
      "primary": true,
      "has_controller": true,
      "controllable": true,
      "mass_kg": 1234.5,
      "com_local_m": [0.0, -1.2, 0.0]
    },
    {
      "id": 1,
      "part_uids": [3],
      "part_count": 1,
      "primary": false,
      "has_controller": false,
      "controllable": false,
      "mass_kg": 320.0,
      "com_local_m": [-1.8, -2.0, 0.0]
    }
  ]
  ```
  - `assembly.id` 用稳定排序：主集合体优先，其余按最小 `part_uid` 升序。
  - `CraftAnalysis.parts[]` 每个零件新增 `assembly_id`。
  - 质量/质心按集合体内部件汇总；未加注/加注口径写清楚（`mass_kg` 用当前湿重；可另给 `dry_mass_kg`）。
- 旧接口继续可用：`CraftAnalysis.mass_*`、`com_local_m` 等应继续描述**主集合体**（即原主载具），避免旧 UI/飞控被自由集合体质量污染；另提供上面 `assemblies` 给新 UI 展示全部集合体。

### 1.2 编辑命令变化

#### `add_part`

保留现有带 `attach_to` 的吸附添加；新增无连接自由添加：

- 当 `attach_to` 为 null/省略，且 craft 已有主控制舱时，不再返回 `root_exists`，而是添加一个自由零件，要求提供 `position_local_m: [x,y,z]`（craft-local 米）；未提供时返回 `invalid_request`，提示自由零件必须给位置。
- 新零件 `parent/parent_node/attach_node = null`，`attach_node` 可以保留 null；其 `position_local_m` 直接使用请求值，并同步 legacy `pos`；不要强制继承父节点或半径。
- 空 craft 的首次零件仍按原规则：主控制舱、作为 root、位置 `[0,0,0]`；`as_root/replace_root` 语义保留。
- 自由零件可以有任何 def（包括另加一个控制舱/发动机/储箱）；但只有 `primary_uid` 所在集合体可控制，其他控制舱只是结构件/载荷，不自动成为第二控制权。

#### `move_part`

保留现有“吸附到节点”的提交；新增自由移动与拆开：

- 请求带 `attach_to: {uid, node}`：沿用现状，把选中零件（连同其子树）吸附到目标节点；仍禁止自环/吸到自身子树。
- 请求不带 `attach_to`（或 `attach_to:null`），带 `position_local_m`：
  - 把该零件从其父节点拆下（若原本有 parent），它成为其子树的根，`parent/parent_node = null`，`attach_node` 可置 null；
  - 保持其整棵子树相对位置不变，把该零件移到请求的 craft-local 位置；
  - 不允许移动 `primary_uid` 主指令舱本身（返回 `cannot_move_root`，但允许移动其子树中的零件）。
- 新增显式 `detach_part { "uid": N }`（或等价命令）：仅断开该零件与父节点的连接，保留当前 `position_local_m` 不变，使其成为自由集合体根；用于 UI“断开连接”。若该零件本已无父节点，返回明确提示或成功无变化（写清楚选一种）。
- 所有位置计算使用现有 `recompute_positions`；自由零件和自由集合体根的显式位置必须被保留，不能被“只有一个根”的逻辑重置到原点。

#### `remove_part`

改为更符合编辑器的删除语义：

- 默认 `cascade=false`：只删除选中零件本身；它的直接子零件不删除，而是变成新的自由集合体根（`parent/parent_node/attach_node = null`，保留原 `position_local_m`，各自子树连接不变）；如果选中零件是 `primary_uid` 主指令舱，仍返回 `cannot_remove_root`，不能删。
- `cascade=true`：删除选中零件及其整棵子树；主指令舱仍不可删（即使 cascade）。
- 删除后清理 `stage_plan` / `stages` 中已删除 uid 引用；保留的子树不要误清。
- 撤销/重做必须能把被删零件和原连接关系完整恢复。

### 1.3 集合体统计与校验

- `sync_and_analyze` / `craft-serve` 状态返回中输出 `primary_uid`、`assemblies`、每个 part 的 `assembly_id`。
- 校验集合体数量、质量汇总正确；没有主控制舱的 craft 仍给 `invalid_controller`。
- 保存/重新打开 craft 文件后，自由零件位置、多个根、连接关系、`primary_uid` 必须完整 round-trip。

---

## 2. 几何锁定与自动调整尺寸（必须）

### 2.1 长度锁定语义

- `node_occupancy` 是节点占用权威；`geometry_locks` 仅表示轴向/端面移动锁，**不锁半径**：
  ```json
  "geometry_locks": { "top": true, "bottom": false, "height": false }
  ```
- 同时提供 `geometry_editability` 便于 UI：
  ```json
  "geometry_editability": {
    "r_top": true, "r_bottom": true,
    "extend_top": false, "extend_bottom": true, "height": true,
    "mean_diameter": true
  }
  ```
  规则：`top occupied → extend_top=false`；`bottom occupied → extend_bottom=false`；两端 occupied → `height=false`；`r_top/r_bottom/mean_diameter` 恒为 true（最终仍受半径范围限制）。
- 半径改动无论该端是否 occupied 都允许；不匹配接口给 warning 不拒绝。
- 高度/长度改动：
  - 两端都 occupied → 返回 `node_occupied`，revision/craft 不变；
  - 仅一端 occupied → 固定该 occupied 端平面，只能移动空闲端；
  - 两端都 free → 依据请求中的 `extend_end`（见下）固定另一端；未给时沿用旧约定固定底面（backward compatible）。
- `set_geometry` 增加可选字段 `extend_end: "top" | "bottom"`：
  - 修改 `height_m` 时指定哪一端是“被拖动/移动”的端面；
  - 若该端 occupied，返回 `node_occupied`，并在错误中说明应拖另一端；
  - 固定端平面在重排后保持原坐标，整体重心/零件 center 做相应平移，不丢失已连接邻居的位置关系；
  - 修改只有半径时不要求 `extend_end`。
- 旧 v4.1 中“已连接端改半径报 `node_occupied`”的测试和实现必须改掉；旧负例改写成“改 occupied 端高度才报错”。

### 2.2 `set_geometry` 与 `auto_resize`

新增可选布尔字段 `auto_resize`（默认 `false`，由 UI 工具栏“自动调整尺寸”开关传入）。

- 改 `r_top_m` / `r_bottom_m` /（UI 计算后的）平均直径：
  - 目标半径先按本零件 shape `[r_min_m, r_max_m]` 校验；
  - 若该端有直接相邻连接件（父或子；**只看直接相邻一个零件，不递归、不沿链传播**），且 `auto_resize=true`，在同一次提交中把相邻件对应接口半径（相邻件的 top 或 bottom，按其连接节点判定）也设为同一目标值；
  - 目标值还必须在该相邻件的 `[r_min_m, r_max_m]` 内；任一受影响零件越界，整笔返回 `ok=false`（错误码建议 `auto_resize_out_of_range`），**不允许只改一半**；
  - 成功时 `geometry`、相邻件几何、`CraftAnalysis`、revision 一次性提交；响应可带 `auto_resized_uids` 便于 UI/测试断言；
  - `auto_resize=false` 或没有相邻件时只改自身；若该端 connected 且半径与相邻件不一致，返回 warning（不拒绝，不改变相邻件）；
  - 改 `r_top` 只影响该端直接邻居的对应端（例如 tank top 接 controller bottom，则改 tank r_top 同步 controller r_bottom）；另一端不动。
- 平均直径由 UI 计算：`target=(r_top+r_bottom)/2`，在同一次 `set_geometry` 请求里同时发送 `r_top_m=target, r_bottom_m=target`（以及 `auto_resize`）；核心按上面规则校验半径范围并同步两端各自直接邻居。
- 如果同时改高度和半径：先验证所有约束，再原子提交；任一失败整笔回滚、revision 不变。
- 警告输出在响应/状态的 `warnings` 中（沿用现有机制），信息要含 uid、端、相差半径和建议。

### 2.3 必需测试

新增 `crates/pcw-core/tests/v5_assemblies.rs`（或等价）覆盖：

1. `ctrl→tank→engine` 两端 occupied：改 `r_top`/`r_bottom` 成功；改 `height` 返回 `node_occupied`，revision 不变；
2. tank 仅顶部 occupied：改顶部半径成功；`extend_end="bottom"` 改高度成功且顶面固定；`extend_end="top"` 被拒；拆下 engine 后底部 free；
3. 两端 free：`extend_end="top"` 时底面固定，`extend_end="bottom"` 时顶面固定；
4. `auto_resize=true` 改 tank 顶部半径：直接相邻 controller 底半径同步；不继续同步 controller 的另一端或更远零件；`auto_resize=false` 不改邻居且出现 warning；目标半径超出邻居范围时整笔失败且双方都不变；
5. 平均直径请求（同时设 rt/rb）两端都有邻居时，两端各自直接邻居同步，均只一跳；
6. 自由零件：空 craft 建主控后 `add_part` 无 attach + 位置成功；`move_part` 自由移动成功；`detach_part` 后父子各成集合体；`remove_part` 默认删除中间件子件变自由集合体保留位置；`cascade=true` 删除子树；主控不可删；
7. `assemblies` 分组、主集合体/自由集合体质量、`part.assembly_id` 正确；旧单树 craft 的 `assemblies` 只有 1 个、旧字段不变；
8. 保存→重新打开后多根、自由位置、连接关系不变。

---

## 3. 发射时的多集合体行为（必须，轻量实现）

目标：自由集合体“参与发射”，作为独立对象运动；不是把它们的质量塞给主箭体。

### 3.1 发射初始化

- 仿真初始化时按连接分量拆成多个集合体：
  - **主集合体**：沿用现有 `Assembly`、质量、质心、惯量、推进、控制、飞控、轨道、`Derived`、HUD 轨迹等全部逻辑；`CraftAnalysis.mass_*` / `Derived.com_local_m` 仍仅指主集合体，旧行为不变。
  - **自由集合体**：每个建立一个轻量独立对象，包含集合体 id、part_uids、质量、初始世界位置（assembly COM 的 ECI/帧坐标）、初始姿态、HP 汇总/各零件 HP、存活标志。
- 初始世界位置：用编辑态 `com_local_m` 相对于主载具 reference/质心与发射台几何换算；保证出现在发射台/箭体旁边正确位置，不叠加到主箭体上。
- 初始姿态：与主载具发射姿态一致（或按 craft-local 到 ENU 的同一入口换算）；MVP 不要求自由集合体自转/控制，姿态可固定。

### 3.2 运动与碰撞

- 自由集合体每步：在核心世界坐标下受中心引力（可用现有 gravity/ECI 框架），以各自的 `position_frame_m` / `velocity_frame_m_s` 积分；不做推力、不做气动控制、不做姿态控制、不消耗燃料、不响应分级/油门/目标姿态。
- 地面/海平面碰撞：当集合体最低点到达地面（由零件几何相对 COM 求最低点）时，按撞击速度对零件施加 HP 伤害，触发损伤/爆炸事件；速度归零或停在地面，不得穿地；不要求完整翻滚/弹跳刚性动力学，但要在文档和报告明确这是 MVP 轻量自由体（无自由体自转、无集合体间互撞）。
- **不模拟集合体之间的相互碰撞**；主载具也不因自由集合体的存在改变质量/推力/气动/轨道（仅主集合体内部件）。
- 自由集合体在地面撞击/爆炸事件带 `assembly_id` / `part_uids`，不要写成“主载具正常落地”。若自由集合体全部损毁，标记 dead，不再积分但保留残骸状态由 UI 呈现。

### 3.3 数据暴露

飞行 `Derived` / 世界状态新增（可命名等价字段，但需在协议文档写清）：
```json
"assemblies": [
  {
    "id": 1,
    "primary": false,
    "alive": true,
    "part_uids": [3],
    "mass_kg": 320.0,
    "position_frame_m": [6371000.0, 2.0, -1.8],
    "velocity_frame_m_s": [0.0, -0.5, 0.0],
    "attitude": [1.0, 0.0, 0.0, 0.0],
    "min_altitude_m": 2.0
  }
]
```
- 主集合体条目也列出（`primary=true`），便于 UI 统一遍历；`position_frame_m` 为 ECI 米（与 `Derived.position_frame_m` 同口径），`attitude` 为 craft-local→ENU（与 `Derived.attitude` 同口径）。
- UI 需要把自由集合体里的每个零件放到世界场景：请同时保证编辑态 `CraftAnalysis.assemblies[].com_local_m` 与零件 `position_local_m` 存在，UI 用“零件 craft-local 位置 − 集合体 com_local + 集合体世界 COM”还原，不再向核心要第二套部件坐标；如你能提供等价的每零件世界位姿字段也可，但别改变旧字段含义。
- 事件：自由集合体触地/损毁/爆炸事件可见，带集合体 id、零件 uid；主 HUD 仍只显示主集合体。

### 3.4 多集合体测试

- 编辑态：`ctrl→tank→engine` + 远处自由 tank：`assemblies` 两个；`mass_kg` 主集合体不含自由 tank；自由 tank 质量单独计入。
- 发射初始：主集合体与自由集合体世界位置相差等于编辑态位置差（换算误差在容差内）。
- 推进仿真若干步：自由集合体高度下降、`velocity_frame_m_s` 竖直向下；主集合体遥测不受自由集合体质量影响；自由集合体不产生主推力/不响应 `set_throttle`。
- 自由集合体落到地面：触发带集合体 id 的碰撞/损伤事件；不穿地；主集合体没有误报“正常落地”。
- 旧单集合体飞行回归测试全部保持通过；新增测试至少覆盖 1 个无连接自由零件和 1 个自由子树（如 tank+engine 未接主控）。

---

## 4. 目录属性 schema（必须，尽量复用现有）

核心已有 `PartDef::mvp_property_schema()` / `build_property_schema()`。本轮以增量方式补全并确保 `catalog` / `craft-serve catalog` 输出包含每个零件完整 `properties`：

```json
"properties": [
  {
    "key": "r_top_m",
    "label": "顶半径",
    "group": "结构",
    "type": "number",
    "unit": "m",
    "min": 0.15, "max": 5.0, "step": 0.05,
    "editable": true,
    "affects_physics": true,
    "submit": "set_geometry"
  }
]
```

要求：

- 三件套字段完整、真实：
  - `ctrl_uncrewed`: `r_top_m`、`r_bottom_m`、`height_m`、`color`（颜色可编辑；若当前 `validate_property` 不支持 color，改为字符串校验并允许 `set_property`）、`dry_mass_kg`（只读）；
  - `tank_steel_kerolox`: `fill`（可编辑 0..1）、`r_top_m`、`r_bottom_m`、`height_m`、`color`、`capacity_kg`（只读）、`dry_mass_kg`（只读）、`propellant_density_kg_m3`（只读）；
  - `engine_kerolox_liquid`: `max_gimbal_deg`、`nozzle_length_m`、`gimbal_rate_deg_s`、`min_throttle`（可编辑）、`color`（如产品支持）、`nozzle_exit_radius_m`、`vacuum_thrust_n`、`vacuum_isp_s`、`base_height_m`、`pivot_offset_m`、`height_m`、`dry_mass_kg`（只读）。
- 每项至少带 `key/label/group/type/unit/min/max/step/editable/affects_physics/submit`；只读项 `editable=false`、`submit="read_only"`；几何项 `submit="set_geometry"`；其他可写项 `submit="set_property"`。
- `affects_physics`：几何/加注/发动机可调参数为 true；`color` 为 false；只读派生依据事实标注。
- 已有 `set_property` 不支持的 key 不要伪造可编辑；`color` 若作为外观属性加入，必须能被 `set_property` 校验并回读，且不影响物理 mass/geometry。
- 不删旧 catalog 字段；新增字段不破坏旧读取者。
- 提供一段真实 `craft-serve catalog` 输出的三件套 `properties` 摘要到报告/证据。

---

## 5. 发射台、油门、速度与轨迹口径（必须核对/补充）

### 5.1 发射场/台面高度

- 不允许 UI 用 Mock 常量 `PAD_TOP_Y=5.0` 推真实核心；核心给出明确口径（优先新增字段，或协议注释写清如何推导）：
  ```json
  "launch_site": {
    "ground_altitude_m": 0.0,
    "pad_top_altitude_m": 0.0,
    "earth_radius_m": 6371000.0
  }
  ```
- 推荐在 `CraftAnalysis` 或飞行初始状态/世界信息中暴露 `launch_site`；若台面高度由载具最低点决定，核心可以直接返回发射初始化后的 `pad_top_altitude_m`（箭体最低点贴台面时的高度），并同时在协议文档说明 `position_frame_m`(ECI)、`com_local_m`、零件 `position_local_m/height_m` 的高度口径。UI 的真实首帧不得再使用 Mock 的 5.0。

### 5.2 真油门回读

- 确认/补充 `set_throttle` 与油门状态读回路径：`Derived.engines[].throttle` 或新增等价的 `controls.throttle` 只读字段，必须返回核心当前实际命令油门（进入飞行页时若 UI 发送 1.0，核心读回 1.0；发 0 读回 0；中间值一致）。
- 初始值必须明确（推荐 UI 显式发送 1.0 后以核心回读为准；核心不得默认显示 1 而实际未写入）。

### 5.3 速度与轨迹

- 核对 `velocity_frame_m_s` 的坐标系/单位，并在协议文档说明如何从它派生地表速度、垂直速度、轨道速度（若已有字段直接给字段名）；UI 不自行用位置差分伪造。
- `trajectory` 保持现有 ECI / `earth_radius_m` / `μ` / history / predicted 结构；apo/peri 无有效值时保持 null，不造假。

---

## 6. 测试、构建与交付

- 新增/更新测试并运行：
  - `cargo test -p pcw-core -p pcw-protocol`（以及 `pcw-headless` 如受影响）；
  - 新增 `v5_assemblies` 测试、更新 v4.1 占用负例（半径修改不再被拒）；
  - 新增多集合体发射仿真测试、保存/加载 round-trip、schema/catalog 测试。
- 重新构建 `target\release\pcw-headless.exe`，确认二进制 mtime 晚于本次源码改动，并把路径/时间写入报告。
- 只改 `crates/**`、`protocol` 文档/类型（如需）、`reports/core/**`；不改 `pcw_ui/**`、`docs/UI_DESIGN.md`、`agent_docs/**`；保留 UI 的未提交改动。
- 新增报告目录 `reports/core/v5/`：
  - `README.md`：改动摘要、口径说明、已知限制（自由集合体为轻量独立体、无自由体自转/互撞、只有主集合体可控）；
  - `assemblies_editor.json`：多根/自由集合体 `assemblies` 输出示例；
  - `auto_resize.json`：auto_resize on/off、越界原子失败、直接邻接只跳一次的响应示例；
  - `free_assembly_flight.json`：发射/下落/触地事件和不同集合体质量分离证据；
  - `catalog_properties.json`：三件套 schema 摘要；
  - `pytest`/`cargo_test.txt`：真实测试输出；
  - `release_exe.json`：exe 路径、mtime、大小。
- 不执行 `git commit` / `git push`。
- 完成后回报：多集合体契约、`set_geometry` 新参数/警告/错误码、`assemblies`/`launch_site`/油门/速度字段口径、测试真实结果、release exe mtime、对 UI 的接入注意事项。

### 完成定义（DoD）

- [ ] 同一 craft 支持主集合体 + 自由集合体，自由添加/移动/拆开/删除均可用且保存 round-trip；
- [ ] 删除中间零件默认保留子件为自由集合体；主指令舱不可删；
- [ ] `set_geometry` 半径不被占用锁；长度按 occupied 端/`extend_end` 正确锁；`auto_resize=true` 只同步直接相邻接口且原子；`auto_resize=false` warning；
- [ ] 发射时每个集合体独立成体：主集合体走完整物理，自由集合体受重力/触地损伤且不并入主载具质量、不响应控制；
- [ ] 三件套 catalog properties 完整、真实可提交；
- [ ] 发射场高度/油门/速度/轨迹口径明确并有真实输出；
- [ ] 测试全通过、release exe 重编译、报告与证据齐备；未改 UI、未 commit/push。