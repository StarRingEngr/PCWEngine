# v3 `craft-serve` 载具编辑服务实测报告

本报告对应 `crates/pcw-core/src/craft_edit.rs`、`crates/pcw-headless/src/main.rs` 的
`craft-serve` 子命令、`tools/pcwformats` v3 目录节点/连接校验以及
`crates/pcw-core/tests/v3_engine.rs`。以下结果均来自本轮实际运行（2026-12-29，release 构建）。

## 1. 启动方式与传输

```powershell
target\release\pcw-headless.exe craft-serve
target\release\pcw-headless.exe craft-serve --craft fixtures\crafts\new.pcwcraft.json
target\release\pcw-headless.exe craft-serve --script script.jsonl
```

- 纯 JSON-Lines：stdin 每行一个 JSON 请求，stdout 每行一个 JSON 响应并立即 flush；stdout 不输出
  任何日志/额外文本，错误诊断写 stderr。空行跳过。
- `--craft <path>` 启动时预先 `open` 该包（失败写 stderr 并非零退出）；`--script <file>` 顺序处理脚本
  后退出，也可交互式从 stdin 读。收到 `close`/`quit` 或 `closing:true` 响应后停止。
- 请求非法 JSON 返回 `{"id":null,"ok":false,"revision":<当前版本>,"error":{"code":"invalid_json",...}}`
  且不改变状态。
- 每次成功 mutation `revision` 递增 1；`undo`/`redo` 也递增；`save` 不改 revision；`open` 重置为 0。

### 1.1 响应信封

成功：

```json
{
  "id": 3, "ok": true, "revision": 2, "can_undo": true, "can_redo": false,
  "craft": { "format": "pcw.craft/1", "parts": [], "connections": [], "stage_plan": [], "…": "…" },
  "analysis": { "entity": 1, "part_count": 5, "wet_mass_kg": 8475.0, "…": "…" },
  "validation": { "errors": [], "warnings": [] }
}
```

- `save`/`save_as` 额外返回 `path`；`close`/`quit` 额外返回 `closing:true`。
- 失败：

```json
{"id": 4, "ok": false, "revision": 2, "error": {"code": "node_occupied", "message": "…"}}
```

失败不改变 craft、undo/redo 栈和 revision；`validation.warnings` 为字符串数组（含 `no_engine`、
`no_command_part`、`stage_plan_pruned:...` 等），`validation.errors` 初始为空数组。

### 1.2 操作集

| op | 请求字段 | 说明 |
|---|---|---|
| `open` | `path` 或 `craft`（完整 `pcw.craft/1` 包或裸 craft 对象） | 归一化节点/连接、计算质量与真实 `CraftAnalysis`，重置 revision/历史 |
| `get_state` | — | 返回当前 craft/analysis/validation |
| `add_part` | `def`, `attach_to?: {uid,node}`, `property_overrides?`, `as_root?`, `replace_root?` | 从内置 `PartCatalog` 校验 def，uid=max+1，自动按节点几何计算 `pos` 与连接 |
| `move_part` | `uid`, `attach_to: {uid,node}` | 改挂载，拒绝根/自身子树/占用节点/不兼容接口；整棵子树平移并保持相对位置 |
| `remove_part` | `uid`, `cascade?: bool` | 禁止删根；有子件需 `cascade:true`；级联删子树并清理 stages / stage_plan 引用 |
| `set_property` | `uid`, `key`, `value` | 按 `property_schema` 校验；v3 可编辑字段 `fill`（0..1 有限数），其余只读报错 |
| `set_stage_plan` | `stage_plan: [...]` | 写入并按核心 `Simulation` 校验 stage_plan，失败 `stage_plan_invalid` |
| `undo` / `redo` | — | 深度上限 100；恢复 craft/analysis/validation，revision+1；空栈报 `nothing_to_undo`/`nothing_to_redo` |
| `save` | 可选 `path` | 无 path 用最近一次 `save_as`/`open` 的路径；写 `.tmp` 后替换目标；无路径报 `no_path` |
| `save_as` | `path` | 先建父目录；返回 `path`；保存完整 package（含同步后的 scenario） |
| `close` / `quit` | — | 返回 `closing:true`，CLI 结束循环 |

错误码全集（实测/源码）：`invalid_json`、`invalid_request`、`invalid_craft`、`invalid_def`、`not_found`、
`no_craft`、`node_not_found`、`node_occupied`、`incompatible_interface`、`root_exists`、
`cannot_move_root`、`cannot_remove_root`、`has_children`、`cycle`、`property_not_found`、
`property_not_editable`、`invalid_value`、`stage_plan_invalid`、`validation_error`、`no_path`、
`nothing_to_undo`、`nothing_to_redo`、`io_error`、`unknown_op`。

## 2. 目录节点、连接与质量分析

- `PartCatalog` 每个 `PartDef` 新增 `attachment_nodes[]`：
  `{id, position_m:[x,y,z], normal:[x,y,z], radius_m, interface_type, accepts:[...]}`。
  - 普通零件：`top`（局部 z=-hz，法向 -Z，`stack`，accepts `["stack"]`）与 `bottom`（z=+hz，+Z，`stack`）。
  - `capsule_mk2` 额外 `interior`（位置 0，法向 -Z，radius=max(0.6·r_min,0.05)，`interior`，accepts `["interior"]`）。
  - `crew_member` / role `crew`：只有 `mount`（位置 0，+Z，`interior`，accepts `["interior"]`）。
  - `PartCatalog.builtin()` 与 `PartDef::procedural` 自动填充；手工反序列化零件可用
    `ensure_attachment_nodes()` 补齐。
- craft 顶层新增可选 `connections[]`：`{parent_uid,parent_node,child_uid,child_node,type}`；
  每个有父件的 part 有一条连接，`type` 为 `stack` 或 `interior`。part 新增可选
  `parent_node`（父件节点 id）与 `attach_node`（自身连接节点 id）；既有 `parent` 仍为父 uid。
- `open`/编辑后 `normalize_craft` 校验对象、parts 非空、uid 唯一非负、parent 存在且无环、位置有限；
  缺失节点时按位置残差 ≤0.05 m + accepts/法向相反精确匹配，否则按 dz 的 bottom/top 兼容回退，
  再回退最佳可用节点（仅外部 JNO 桥接会用到不严格兼容回退，见 `docs/JNO_BRIDGE.md`）。
- `add_part` 计算规则：`child_pos = parent_pos + R_parent·parent_node.position - R_child·child_node.position`。
  新件默认 `rot:[1,0,0,0]`、`fill:1.0`、`render: role!="crew"`、`source_ref:{created_by:"craft-serve"}`；
  `parent_node` 必须未被占用；`attach_to` 缺失时已有零件报 `root_exists`（`as_root:true` 需同时
  `replace_root:true` 清空旧 root/stages/stage_plan 再重建 uid 0）。
- `fill` 可编辑且真实参与质量：`CraftAnalysis.wet_mass_kg = dry_mass + 实际 propellant_kg`、
  `delta_v_vac_m_s` 和 stages[].propellant/wet/dv 均按实际装填量计算（v3 顺带修正了
  `craft_analysis` 误用 capacity 作为 wet mass 的问题；满箱默认值不变）。
- `sync_and_analyze` 重建 embedded scenario 的 parts（含 `uid/parent_node/attach_node/fill`）、
  stage_plan、contact_radius、实体位置后，调用与运行时完全相同的
  `Simulation::new` + `Simulation::craft_analysis(1)` 计算 analysis。

## 3. 实测结果

### 3.1 CLI 脚本实测（fixture 5 件，真实 JSON-Lines I/O）

执行 `target\release\pcw-headless.exe craft-serve --craft fixtures\crafts\new.pcwcraft.json --script target\v3_cs_script.jsonl`，
18 条请求逐条返回且退出码 0：

| id | 请求 | 结果 |
|---:|---|---|
| 1 | `get_state` | ok rev 0，5 件，wet 8475 kg，`connections=4` |
| 2 | `remove_part uid=4` | ok rev 1，4 件，wet 8395 kg |
| 3 | `add_part crew_member attach_to {0,interior}` | ok rev 2，5 件 wet 8475 kg，`parent_node=interior, attach_node=mount, render=false` |
| 4 | `add_part fuel_tank_medium attach_to {2,bottom}`（已占） | `node_occupied`，rev 仍 2，craft 不变 |
| 5 | `set_property uid=2 fill=0.5` | ok rev 3，propellant 3200 kg，wet 5275 kg，delta-v 降低 |
| 6 | `set_property dry_mass_kg` | `property_not_editable`，rev 不变 |
| 7 | `set_property fill=1.5` | `invalid_value`，rev 不变 |
| 8 | `move_part uid=2 attach_to {3,bottom}`（父子环） | `cycle`，rev 不变 |
| 9 | `move_part uid=0` | `cannot_move_root`，rev 不变 |
| 10 | `remove_part uid=0` | `cannot_remove_root`，rev 不变 |
| 11 | `remove_part uid=2 cascade=false` | `has_children`，rev 不变 |
| 12 | `set_stage_plan`（Liftoff + Recovery 两级） | ok，stage plan 校验通过 |
| 13 | `undo` | ok，撤销 stage plan 更改 |
| 14 | `redo` | ok，恢复 stage plan |
| 15 | `save_as target\v3_saved.pcwcraft.json` | ok，返回 path，revision 不改 |
| 16 | `save`（使用记忆路径） | ok |
| 17 | `open` 已保存包 | ok，revision 重置 0，craft/analysis 与保存前完全一致 |
| 18 | `quit` | `closing:true` 并退出 |

另外单独验证（`v3_engine.rs` 12 项测试）：
- 合法移动 `uid=3` 发动机到 chute `top` 后，`parent=1,parent_node=top,attach_node=bottom`，
  `pos.z=-5.379538 m`（与 `parent_pos + pnode.position - cnode.position` 一致），连接表更新；
  undo 回到初始 craft/analysis **逐字段相等**，redo 恢复修改后状态。
- `add_part` 接口不兼容（crew_mount 挂到 chute top）报 `incompatible_interface`；未知 def `invalid_def`；
  未知节点 `node_not_found`；`open` 裸 craft 无路径 `save` 报 `no_path`。
- `undo/redo` 后 `craft` 与 `analysis` 与原始快照逐字段相等。
- `save_as` + `open` 重开后 `analysis` 相等；`craft.stage_plan` 与 `connections` 保留；
  用保存包内 scenario 构造全新 `Simulation` 查询 `craft_analysis` 与 craft-serve 返回**完全一致**。
- 运行时 `serve` 对同一保存包内 scenario 的 `query craft_analysis` 与 craft-serve 输出 equality=true
  （wet 8475.0、delta_v 等全部字段一致）。

### 3.2 性能（50 件链式堆叠，release）

`v3_craft_serve_50_parts_edit_performance`：从单件 capsule 开始连续 49 次
`add_part fuel_tank_medium` 挂到当前末端 `bottom`，每次完整 `handle_request`（归一化 + 质量/COM/
接触半径 + scenario 构造 + `Simulation::new` + `craft_analysis` + 连接表 + revision 入栈）：

- 49 次编辑平均 **1.042 ms/次**，最大 **1.922 ms/次**（release 实测）；
- debug 构建平均 2.848 ms、最大 4.870 ms；
- 结果：50 件、revision 49、wet_mass > 8475 kg、validation errors=0，无超时/栈溢出。

## 4. 已知限制与对接说明

- `save` 在 Windows 上采用写 `.tmp` 后 `remove_file`+`rename` 的非原子替换（进程崩溃窗口仍在，
  不改变用户原文件以外内容）；目标目录自动创建。
- `move_part` 计算新位置时子件按 identity 旋转处理（当前编辑器/夹具旋转均为 identity；若部件有非
  单位 `rot`，位置仅平移，姿态旋转保持原字段不变）。
- `add_part` 不自动构造对称镜像件；多根离散 JNO 包 normalized 后可打开/分析，但新增 root 需要
  `replace_root:true` 显式替换。
- `analysis`/`validation` 每次修改都会运行真实核心求解（20 Hz 初始化但不推进时间），因此保证与
  运行时 `serve` 的 `CraftAnalysis` 完全一致。
- 运行时 `pcw-headless serve` 协议能力列表新增 `ground:rigid_body`、`derived:gimbal_geometry`、
  `data:attachment_nodes`、`data:craft_connections`、`service:craft-serve`，旧客户端可忽略新增字符串。
- 对接方式（UI 侧）：启动 `craft-serve --craft <path>`，按行发送 `{"id":..,"op":..}`；每次响应用
  `ok/revision/craft/analysis/validation/can_undo/can_redo/error` 更新模型；不要自行重算质量/连接，
  可编辑性只看 `PartCatalog.property_schema[].editable`（当前仅 `fill` 为 true）。

<!-- v4-core-report:begin -->

# v4 craft-serve 编辑服务补充实测（`mvp_v4`）

- 来源：`tools/pcwformats/mvp_v4_report.py` 真实 craft-serve JSONL 会话；完整返回见 `reports/core/mvp_v4.json`。
- catalog：共 21 个 def，MVP 可见三件（`ctrl_uncrewed` / `tank_steel_kerolox` / `engine_kerolox_liquid`）；旧零件 `mvp_visible=false` 列表=['battery', 'capsule_mk1', 'capsule_mk2', 'crew_member', 'decoupler', 'engine_chem_l', 'engine_chem_m', 'engine_chem_m2', 'engine_electric', 'engine_ffre', 'engine_ntp', 'engine_zpinch', 'fuel_tank_large', 'fuel_tank_medium', 'fuel_tank_small', 'parachute_canister', 'probe_core', 'truss']。
- 操作结果：new=True；add_part (tank, 半径不匹配允许 + warning)=True；add_part (engine + property_overrides)=True；engine set_geometry → not_parametric=not_parametric；tank set_geometry 越界 → invalid_geometry 且 revision 不变=invalid_geometry；tank set_geometry 合法=True；set_property nozzle_length_m=True；set_property max_gimbal_deg=True；set_property 几何键 → 拒绝=property_not_found；undo=True；redo=True；redo 与 reopen 相等=True；redo analysis 与 reopen 相等=True
