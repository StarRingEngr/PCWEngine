# PCWEngine 核心 v5 同步报告（多集合体 / 几何联动 / 目录 schema / 发射与口径）

本目录记录按 `agent_docs/09_core_v5_sync.md` 与 `agent_docs/08_ui_layer_v5.md` §0/§3/§7 完成的核心 v5 工作与**真实运行证据**。本任务未修改 `pcw_ui/**`、`docs/UI_DESIGN.md`、`agent_docs/**`，未执行 `git commit/push`，保留了工作区中 UI 的未提交改动。

## 1. 改动摘要

- **多集合体编辑模型**：`craft.parts[]` 仍为唯一部件存储；按 `parent` 连接边求连通分量得到 `CraftAnalysis.primary_uid`、`assemblies[]`、`parts[].assembly_id`。`primary_uid` 指向主指令舱（MVP 为 `ctrl_uncrewed`），旧字段（`total_mass_kg/dry_mass_kg/wet_mass_kg/com_local_m/inertia_local_kg_m2/engines[]/stages[]/thrust/TWR/delta_v` 等）继续只描述**主集合体**；`parts[]` 列出全部零件并带 `assembly_id`。
- **编辑命令**（`crates/pcw-core/src/craft_edit.rs`）：`add_part` 支持无 `attach_to` + `position_local_m` 的自由添加；`move_part` 支持自由移动/拆下子树与 `attach_to` 吸附；新增 `detach_part`；`remove_part` 默认只删选中件并把直接子件提升为自由集合体根（`cascade=true` 才删子树）；主指令舱禁止移动为自由根/删除；`undo/redo` 完整恢复连接；保存/重新打开保留 `primary_uid`、多根、自由位置与连接。
- **几何锁定与联动**：`node_occupancy` 为占用权威；`geometry_locks` 只锁端面/轴向，不锁半径；新增 `geometry_editability`；`set_geometry` 新增 `extend_end` 与 `auto_resize`，半径永远允许修改，长度按 occupied 端/`extend_end` 锁定并固定已占用端平面；`auto_resize=true` 仅同步直接相邻一个零件的对应接口半径（不递归），越界整笔原子失败 `auto_resize_out_of_range`；`auto_resize=false` 不匹配只给含 uid/端/差值/建议的 warning。
- **发射多集合体**（`scenario.rs`/`simulation.rs`/`derived.rs`/`state.rs`）：主集合体走完整飞行动力学/推进/飞控/轨道；每个自由集合体是轻量独立体，仅受中心引力与最低点触地，按冲击能量造成 HP 伤害/爆炸/损毁；事件带 `free_assembly:true`、`assembly_id`、`part_uids` 等；不并入主质量/推力/控制，不响应油门/姿态/分级。
- **目录 schema**（`builder.rs`）：`catalog` / `craft-serve catalog` 在保留旧 `property_schema` 的同时输出三件套完整 `properties[]`（`key/label/group/type/unit/min/max/step/editable/affects_physics/submit` 等）；`color` 可 `set_property` 校验并回读，不影响质量/几何；`submit=set_geometry` 的几何键若误走 `set_property` 返回 `property_not_editable`。
- **口径暴露**：`CraftAnalysis`/`Derived` 增加 `launch_site`；`Derived.controls.throttle` 真实回读 `e.control.throttle`；`Derived.assemblies[]` 给出每个集合体的 ECI 位置/速度/姿态/最低点高度/存活状态。
- **协议文档**：根 `06_AIAgent_Protocol.md` 增加 v5 补充章节（字段/命令/错误码/事件/口径/限制）；`pcw-protocol` capabilities 增加 v5 能力字符串（保留旧字符串不变）。

## 2. 字段与接口契约

### 2.1 `CraftAnalysis`
- 顶层新增：`primary_uid`、`assemblies[]`、`launch_site`。
- `assemblies[]`：`{id, part_uids, part_count, primary, has_controller, controllable, mass_kg, dry_mass_kg, com_local_m}`。
  - `id`：主集合体固定 `0`；其余按最小 `part_uid` 升序稳定编号。自由控制舱仅作为结构件，`controllable=false`。
  - `mass_kg` 为当前湿重（干重 + 当前剩余推进剂）；`dry_mass_kg` 另给。
- `parts[]` 新增/保持：`assembly_id`、`node_occupancy:{top,bottom}`、`geometry_locks:{top,bottom,height}`、`geometry_editability:{r_top,r_bottom,extend_top,extend_bottom,height,mean_diameter}`。
  - `height = top_occupied && bottom_occupied`；`extend_top = !top_occupied`；`extend_bottom = !bottom_occupied`；`r_top/r_bottom/mean_diameter` 恒为 `true`（仍受 shape 范围限制）。

### 2.2 `craft-serve` 命令与错误语义
- `add_part`：
  - 带 `attach_to` 保持吸附；无 `attach_to` 且 craft 非空：MVP craft 添加自由零件，**必须给 `position_local_m`**；缺少返回 `invalid_request`（提示自由零件必须给位置）。旧非 MVP legacy craft 保留旧 `root_exists` 兼容。
- `move_part`：带 `attach_to` 吸附；不带（或 `attach_to:null`）且有 `position_local_m`：拆下并成为子树根、整棵子树刚体平移、保留显式位置；移动 `primary_uid` 本身返回 `cannot_move_root`。
- `detach_part {"uid":N}`：有父时清空 `parent/parent_node/attach_node` 并保留 `position_local_m`，响应 `detached:true`；**本已无父时选择“成功无变化”语义**：`ok:true, detached:false, message` 含 `no parent`，`revision` 不变、不写 undo。
- `remove_part`：默认 `cascade=false` 仅删自身，直接子件成为自由集合体根并保留原位置，清理 `stage_plan/stages` 中已删 uid 引用且不误清保留子树引用；`cascade=true` 删整个子树；选中 `primary_uid` 始终 `cannot_remove_root`（cascade 也不行）。旧非 MVP legacy craft 保留 `has_children` 兼容。
- `set_geometry`：
  - 半径：**永远允许改**（先按本件 `[r_min_m,r_max_m]` 校验），不再因 occupied 拒绝。
  - 高度：两端 occupied → `node_occupied`（revision/craft 不变）；仅一端 occupied 固定该端平面；`extend_end:"top"` 表示移动顶面/固定底面，`"bottom"` 表示移动底面/固定顶面；移动端 occupied → `node_occupied`，message 指明哪端 occupied、应改另一端或先拆下哪个连接；两端 free 未给 `extend_end` 时保持旧约定固定底面。
  - `auto_resize:true`：本次改变半径的端点只同步直接相邻一个零件（父或子对应接口）——1 跳、不递归；平均直径同时传 `r_top_m`/`r_bottom_m` 时两端各自同步各自直接邻居。任一受影响零件越界 → `auto_resize_out_of_range`，整笔回滚、revision 不变；成功响应附 `auto_resized_uids`（升序）。
  - `auto_resize:false`：只改自身；不匹配 warning 原文示例：`interface_radius_mismatch: 连接面半径不同：uid 1 bottom 1.300 m / uid 2 top 1.000 m，相差 0.300 m；请匹配两端半径或开启 auto_resize=true`。
  - 旧错误码保留；`set_property` 修改 `submit=set_geometry` 几何键返回 `property_not_editable`。

### 2.3 `catalog.properties`
真实 `pcw-headless craft-serve --script` 的 `{"op":"catalog"}` 输出摘要见 `catalog_properties.json`：
- `ctrl_uncrewed`（5 字段）：`r_top_m`、`r_bottom_m`、`height_m`（editable=true, affects_physics=true, submit=set_geometry）、`color`（editable=true, affects_physics=false, submit=set_property）、`dry_mass_kg`（只读 submit=read_only）。
- `tank_steel_kerolox`（8 字段）：`fill`（可编辑 0..1, set_property, affects=true）、`r_top_m/r_bottom_m/height_m`（set_geometry, affects=true）、`color`（set_property, affects=false）、`capacity_kg`、`dry_mass_kg`、`propellant_density_kg_m3`（只读）。
- `engine_kerolox_liquid`（12 字段）：`max_gimbal_deg`、`nozzle_length_m`、`gimbal_rate_deg_s`、`min_throttle`（editable, set_property, affects=true）、`color`（set_property, affects=false）、`nozzle_exit_radius_m`、`vacuum_thrust_n`、`vacuum_isp_s`、`base_height_m`、`pivot_offset_m`、`height_m`、`dry_mass_kg`（只读）。
- 每项均含 `key/label/group/type/kind/unit/min/max/step/editable/affects_physics/submit`（无范围/步进的键保留 `null`）；`color` 已实测可 `set_property` 写入 `#ff5500` 并回读，且总质量/高度不变；非字符串颜色返回 `invalid_value`。

### 2.4 发射时多集合体（`Derived.assemblies[]` 与事件）
`Derived.assemblies[]` 同时列出主集合体（`primary:true`）与自由集合体：
`{id, primary, alive, part_uids, mass_kg, position_frame_m, velocity_frame_m_s, attitude, min_altitude_m[, on_ground]}`。
- `position_frame_m`：实体 frame（Earth ECI）COM 位置 m；`velocity_frame_m_s`：同 frame COM 惯性速度 m/s；`attitude`：craft-local→ENU `[w,x,y,z]`（与 `Derived.attitude` 同口径）；`min_altitude_m`：最低点相对地表高度 AGL；`on_ground` 仅自由条目提供。
- 自由初始世界位置 = 主载具参考 ECI + 发射姿态旋转（`自由 com_local_m - 主 com_local_m`）。
- 自由触地/损伤/爆炸事件 `data` 带 `free_assembly:true`、`assembly_id`、`part_uids`、`impact_speed_m_s`、`position_frame_m`、`energy_j`/`radius_m` 等；主 `Derived.parts[]/engines[]`、质量、推力、控制均只含主集合体；自由触地不产生主 `Landed` 误报。
- **MVP 明确限制**：自由集合体无自转/翻滚/弹跳刚体动力学、无集合体间互撞、无推力/气动/燃料消耗/分级/油门/姿态响应；全部零件损毁后 `alive=false, mass_kg=0` 并冻结位置（保留残骸状态供 UI 展示）。只有主集合体可控。

### 2.5 `launch_site` / 油门 / 速度口径
- `launch_site`（`CraftAnalysis` 与 `Derived`）：`{"ground_altitude_m":0.0,"pad_top_altitude_m":0.0,"earth_radius_m":6371000.0}`。口径：内置 Earth 为球面地表 R=6371000 m，地面基准 `ground_altitude_m=0`；发射台/夹具理想贴地，台面高度 `pad_top_altitude_m=0`（与地面同基准）；箭体最低点被夹持在地表 R 处（`|position_frame_m|=R+最低点相对COM偏移`）。UI 不得再用 Mock `PAD_TOP_Y=5.0`，应从 `Derived.position_frame_m`、`com_local_m`、`parts[].position_local_m/height_m/nozzle_exit_local_m` 推导首帧。
- 油门：`Derived.controls = {throttle,pitch,yaw,roll}`；`controls.throttle` 直接等于 `e.control.throttle`。`SendInput/set_throttle` 写入后立即回读；初始 0.0，实测发送 `0.42 / 1.0 / 0.0 / 1.0` 回读逐项一致。旧 `Derived.control` 与 `engines[].throttle`（运行时上一拍节流）保留。
- 速度：`Derived.velocity_frame_m_s` 为实体 frame（Earth ECI）COM 惯性速度 m/s；`speed_m_s=norm(v)`；`vertical_speed_m_s=dot(v, r_hat)`（`r_hat=position_frame_m/|position_frame_m|`，向外为正）；`horizontal_speed_m_s=sqrt(max(0,speed²-vertical²))`；Earth 默认 `rotation_rate=0`，地表速度与惯性速度数值相同；轨道速度可直接取 `trajectory.velocity_eci_m_s` 或 `sqrt(mu/|r|)`。`trajectory` 结构不变，亚轨道 history/predicted 有效，apo/peri 无效时为 `null`。

## 3. 真实测试与证据

### 3.1 测试结果（`cargo_test.txt`）
运行命令（真实执行，完整输出见 `cargo_test.txt`）：

```powershell
D:\dev\cargo\bin\cargo.exe test -p pcw-core -p pcw-protocol -p pcw-headless --no-fail-fast
```

结果：**68 passed / 0 failed / 0 ignored**：
- `pcw-core` 单元测试 18 passed；
- `v2_engine` 11、`v3_engine` 12、`v4_engine` 8、`v5_assemblies` 7（新增）全部通过；
- `pcw-protocol` `tests/protocol.rs` 12 passed；
- `pcw-headless` 0 tests（可编译，无单测）。

`v4_engine` 的 U5 旧半径负例已按 v5 语义更新（occupied 半径允许改；改为验证 occupied 端高度/端面拒绝且 revision/craft 不变）。`v3_engine` 旧 legacy 语义（`root_exists`/`has_children` 等）保持通过。

### 3.2 多集合体编辑（`assemblies_editor.json`）
由 `cargo run -p pcw-core --example v5_evidence` 实际调用 `CraftEditor` 生成。关键真实值：
- 新建 `ctrl_uncrewed`：`primary_uid=0`，`assemblies=[{id:0, part_uids:[0], mass_kg:522.446685, dry_mass_kg:522.446685}]`。
- 自由添加无位置 → `ok:false, error.code:"invalid_request"`，revision 不变。
- 自由 tank `[3.0,-1.0,0.5]` → `assemblies` 2 条：主 `[0]` 质量仍 522.446685；自由 `[1]` 质量 11759.170483；主质量/质心/干重不变，`parts[1].assembly_id=1`。
- 自由 tank 下挂 engine → 自由集合体 `part_uids:[1,2]` 质量 12219.170483；主质量仍 522.446685。
- 自由移动 tank 到 `[5.0,0.5,-1.0]` → engine 相对位置保持（tank→engine 差仍 4.015 m）。
- 吸附回主控 bottom → `assemblies` 合并为 `[0,1,2]` 质量 12741.617168；移动主控被拒 `cannot_move_root`。
- `detach_part` engine → `assemblies=[0:[0,1] 12281.617168, 1:[2] 460.0]`，engine 位置保持；再次 detach 无父 → `ok:true, detached:false`，revision 保持 6。
- 默认 `remove_part` 中间 tank → 剩余 `[0,2]`，engine `parent=null` 且位置保持 `[0,-5.715,0]`，主质量 522.446685；undo 完整恢复 tank 与 engine 连接；主控 `remove_part`（含 cascade）→ `cannot_remove_root`；`cascade=true` 删 tank+engine → 只剩 `[0]`。
- 保存→打开 round-trip：4 零件、2 集合体、`primary_uid=0`、parent/position 全一致，`parts_parent_positions_equal=true`，主/自由集合体质量前后相同。

### 3.3 `set_geometry` 与 `auto_resize`（`auto_resize.json`）
场景 `ctrl0 → tank1 → ctrl2`，初始三者 `r_top=r_bottom=1.0`：
- `auto_resize=true` 改 tank1 `r_top=1.25` → `ok:true`，`auto_resized_uids=[0]`：仅 ctrl0 `r_bottom=1.25` 同步；ctrl0 `r_top` 仍 1.0、ctrl2 两侧仍 1.0（只跳 1 次，不递归）。
- `auto_resize=false` 改 tank1 `r_bottom=1.3` → `ok:true`，`auto_resized_uids=[]`，ctrl2 仍 `r_top=1.0`；warning 原文含 uid 1/uid 2、bottom/top、相差 0.300 m、`auto_resize=true` 建议。
- 原子越界：请求 ctrl0 `r_bottom=0.18`（ctrl0 合法范围 0.15..5.0，但相邻 tank1 范围 0.20..5.0）+ `height=3.4` + `auto_resize=true` → `ok:false, error.code:"auto_resize_out_of_range"`，message 指明相邻 uid 1 top 范围，revision 5 不变，`craft_equal_before_after=true`（高度也回滚）。
- 平均直径：tank1 `r_top=r_bottom=1.35` + `auto_resize=true` → `auto_resized_uids=[0,2]`，ctrl0 `r_bottom=1.35`、ctrl2 `r_top=1.35`，ctrl0 `r_top` 仍 1.0、ctrl2 `r_bottom` 仍 1.0。
- `extend_end`：tank 仅 top occupied 时 `extend_end="bottom"` 改高 3.5→4.3 成功，顶面固定前 -1.4500000000000002 m、后 -1.4499999999999997 m（差 4.44e-16 m）；`extend_end="top"` 返回 `node_occupied`，message 指出 top 被 parent uid 0 node 'bottom' 占用并建议改用 `bottom` 或先拆父连接，revision 不变。
- 另在 `v5_geometry_radius_always_editable_and_length_locking` / `v5_geometry_single_occupied_end_detach_and_unlock` 中实测：occupied top/bottom 半径修改均 `ok:true`；两端 occupied 高度拒绝 `node_occupied` 且 revision/craft 不变；拆下 engine 后 tank bottom 解锁改高成功。

### 3.4 发射自由集合体（`free_assembly_flight.json`）
场景：主 `ctrl0+tank1+engine2` + 自由单 tank3 `[6,25,0]` + 自由子树 tank4+engine5 `[-3,32,0]`；真实 `Simulation` 运行。
- 编辑态质量分离：主 `total_mass_kg=12741.617168`（`assemblies[0].mass_kg` 同值）；自由1 `11759.170483`；自由2 `12219.170483`；主集合体不包含自由质量。
- 初始位置换算：自由1 期望/实际 ECI 误差 0.0 m，自由1 编辑态 COM 距离 28.791705912 m == 世界 COM 距离 28.791705912 m；自由2 编辑态/世界距离均 35.193007162 m，误差 0.0 m。自由初始最低点高度分别 29.730 m、35.200 m。
- 油门真实回读：命令 `[0.42, 1.0, 0.0, 1.0]` → `Derived.controls.throttle` 与 state `control.throttle` 逐项为 `[0.42, 1.0, 0.0, 1.0]`。
- 模拟 50 ticks：主发动机最大推力 91319.379496 N；自由体全程径向速度不向上（不响应主油门/分级）；主 `Derived.parts` 仅 `[0,1,2]`、`engines` 仅 `[2]`；主 `Landed` 事件数 0，结束 `landed=false`。
- 自由事件计数：`GroundContact=2`、`PartDamaged=3`、`PartDestroyed=3`、`Explosion=2`，每条自由事件带 `free_assembly:true` 与 `assembly_id`。自由1 触地冲击 24.059450 m/s（uid 3）；自由2 触地冲击 26.514456 m/s（uid 4）；两个储罐爆炸能量各 221619583377.3315 J；爆炸近场进一步将自由2 engine uid5 损毁（damage 307804976.9129604）。
- 损毁后：两个自由集合体 `alive=false, mass_kg=0.0, on_ground=true`，位置分别约 `[6371001.75, 5.999972, 0]`、`[6371003.185, -2.999983, 0]`（未穿地，最低点高度 0）；再积分 10 ticks 位置位移均为 0.0 m（冻结）。主集合体结束质量 12591.878004 kg（仅自身发动机耗推进剂），部件/发动机仍仅主集合体。

### 3.5 目录与 release exe
- `catalog_properties.json` 来自真实 `pcw-headless craft-serve --script` 的 `{"id":1,"op":"catalog"}` 输出；三件套 `properties` 数量分别为 5 / 8 / 12，摘要字段齐全。
- `release_exe.json`：`D:\PCWEngine\target\release\pcw-headless.exe`，size `5453824` bytes，SHA256 `236b4e325ef162a74db1cf92855fe31fdc16931e9a6480fc793fd8f8d1745b7e`，mtime `2026-12-30T06:09:10.1668899Z`（本地 `2026-12-30T14:09:10.1668899+08:00`），最新源码修改时间 `2026-12-30T06:02:51.9452013Z`，`exe_mtime_later_than_newest_source=true`。

## 4. 文件清单（本任务实际改动/新增）

- 核心源码：`crates/pcw-core/src/builder.rs`、`craft_edit.rs`、`state.rs`、`scenario.rs`、`simulation.rs`、`derived.rs`（以及为 `EntityDef.primary_uid` 适配的 `crates/pcw-verify/src/scenarios.rs` 字面量、`crates/pcw-core/src/sync.rs` 测试字面量）。
- 测试/工具：`crates/pcw-core/tests/v5_assemblies.rs`（新增 7 测试）、`crates/pcw-core/tests/v4_engine.rs`（U5 旧负例更新为 v5 语义）、`crates/pcw-core/examples/v5_evidence.rs`（可复现证据生成）。
- 协议：`crates/pcw-protocol/src/protocol.rs`（capabilities 增加 v5 字符串，保留旧能力）、根 `06_AIAgent_Protocol.md`（v5 契约章节）。
- 证据：`reports/core/v5/README.md`、`assemblies_editor.json`、`auto_resize.json`、`free_assembly_flight.json`、`catalog_properties.json`、`cargo_test.txt`、`release_exe.json`。

## 5. UI 接入注意事项

1. `CraftAnalysis.parts[]` 的 `node_occupancy/geometry_locks/geometry_editability` 是手柄/只读态的权威；半径手柄永远可用（只做 shape 范围钳制），绿色长度手柄仅在对应 `extend_top/extend_bottom` 为 true 时可用，两端 occupied 时高度只读。长度提交必须带 `extend_end`；平均直径一次性提交 `r_top_m=r_bottom_m=target`（可带 `auto_resize`）。
2. `auto_resize` 默认 false；UI 工具栏开关需显式传入。错误 `auto_resize_out_of_range` 时整笔未改，请以核心返回的 revision/craft/analysis 回滚本地预览；warning 在 `validation.warnings` 字符串中，格式为 `interface_radius_mismatch: ...`。
3. 自由零件添加必须传 `position_local_m`；`detach_part` 无父时是成功 no-op（revision 不变）；默认 `remove_part` 不删子件，仅删除中间件后子件变自由集合体，删除主指令舱会被 `cannot_remove_root` 拒绝。
4. 场景中自由集合体的每零件世界位置请用 `CraftAnalysis.parts[].position_local_m - 对应 assemblies[].com_local_m + Derived.assemblies[].position_frame_m`（或直接用 `Derived.assemblies[]` 的 COM）；自由/主条目都在 `Derived.assemblies[]`，主 HUD 只消费顶层 `Derived` 旧字段。自由体 `alive=false` 时保留残骸位置显示，不要移除 UI 对象。
5. 首帧发射台基准使用 `Derived.launch_site`（地球半径 6371000、地面/台面高度 0）与 `Derived.position_frame_m`（ECI COM），不要再使用 Mock `PAD_TOP_Y=5.0`；油门显示以 `Derived.controls.throttle` 为准，速度显示优先使用 `speed_m_s/vertical_speed_m_s/horizontal_speed_m_s`，不要用位置差分伪造。
6. 属性面板按 `catalog.properties[].submit` 路由：`set_geometry` → `set_geometry`；`set_property` → `set_property`；`read_only` → 只读。`color` 为外观字段（`affects_physics=false`），可本地预览但最终以核心回读为准。
7. 协议兼容性：均为**增量字段/新命令/新错误码**，旧 `CraftAnalysis`/`Derived`/`property_schema`/旧命令语义保留；旧非 MVP legacy craft 的 `root_exists`/`has_children` 行为仅对旧件保留，新 MVP 三件套走 v5 多集合体语义。
8. 已知限制请 UI/验收按第 2.4 节展示并说明：自由集合体无自转/翻滚/互撞；自由体不参与推力/分级/油门/飞控；只有主集合体可控。任何无法满足的 v5 契约项：**无阻塞项**，全部 DoD 项已实现并有真实运行证据。