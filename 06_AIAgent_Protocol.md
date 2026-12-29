# 06 AI 操控协议与权限

## CIL 定义
- 按 Command Interface Layer 处理，不嵌入 .NET CLR。
- 需要 CLR 时走协议层绑定，不进核心。

## 协议能力
- 命令：步进、暂停、恢复、配置、加载场景、发输入。
- 查询：状态、派生量、事件、快照、遥测。
- 批量：批量步进、批量查询、录制/回放。
- 自主测试：断言接口、基准运行、报告产出。

## 权限分级
- 只读：查询。
- 控制：命令、步进、暂停。
- 状态修改：改物理状态（需显式授权，审计记录）。
- 配置：改步长/模型/协议（需显式授权）。

## 审计
- 所有命令带来源标识，记录审计日志。
- 回放可重现命令序列。

## 无头优先
- CI/自主测试默认无头形态。
- 协议版本化，向后兼容策略在此文档维护。

---

## 实现附录（pcw-protocol，2026-12-28）

### 传输与报文
- 本地 IPC：JSON Lines（每行一个 JSON 对象），默认 stdio（`pcw-headless serve [--scenario <file>]`）；可选 TCP（`--tcp 127.0.0.1:<port>`，每个连接独立会话，顺序服务）。
- 请求：`{"protocol":"pcw/1","id":<u64>,"source":"<来源标识>","payload":{"op":"hello|command|query|batch", ...}}`。
  - `command` 载荷直接是 `pcw-core` 的 `Command`（serde 标签字段 `command`）；`query` 载荷直接是 `Query`（标签字段 `query`）。
  - `batch`：`{"op":"batch","ops":[<payload>, ...]}`，逐项独立返回 `{"ok":true,"result":...}` 或 `{"ok":false,"error":{...}}`；嵌套深度上限 4，超限返回 `invalid_argument`。
- 响应：`{"protocol":"pcw/1","id":<u64>,"ok":true,"result":<值>}` 或 `{"protocol":"pcw/1","id":<u64>,"ok":false,"error":{"code":"...","message":"...","hint":"(可选)"}}`。
- 事件通知：命令产生的新核心事件在响应行之后逐行发送：`{"notification":"event","protocol":"pcw/1","event":<SimEvent>}`。按事件 id 游标只发送新事件；查询不产生通知；也可用 `query: events` 权威拉取。

### 实现的操作集
- `hello`：握手。请求可带 `protocol_version`、`client`；成功返回 `protocol`、`protocol_version`、`min_supported_version`、`supported_versions`、`capabilities`、`permissions`、`scenario_loaded`、`scenario`、`compatibility_policy`。`protocol_version` 不匹配返回 `incompatible_protocol_version`。
- 命令 `Command`：`Step {ticks}`、`Pause`、`Resume`、`SetTimeScale {scale}`、`LoadScenario {scenario}`、`SendInput {entity, throttle?, pitch?, yaw?, roll?}`、`SetState {entity, pos?, vel?, mass?, attitude?, ang_vel?}`、`Configure {dt_core?, domains?, history?}`、`RecordStart {label?, checkpoint_interval?}`、`RecordStop`、`Replay {recording}`、`GrantPermission {permission, grant, reason}`、`ScheduleEvent {tick, kind, message?, data?}`。
- 查询 `Query`：`State`、`Derived`、`Events`、`CausalChain`、`Snapshot {kind:"full"|"delta"}`、`History`、`Telemetry`、`Audit {limit}`、`Permissions`、`Capabilities`、`Recording`、`Models`、`PartCatalog`（只读扩展，见下）。
- 错误码：`bad_request`（JSON/载荷无法解析）、`unsupported_operation`（未知 op 或未知 command/query 变体，不改变引擎状态且 id 保留）、`incompatible_protocol_version`、`no_scenario_loaded`（空会话执行数据操作）、`permission_denied`、`invalid_argument`（参数/状态约束不满足）、`execution_failed`（其他引擎错误）。

### 只读扩展：零件目录与推进遥测（第一次飞行 3D UI，2026-12-28）
本次只做**只读、增量、向后兼容**的协议/核心扩展，不改变既有命令/查询语义、物理模型、零件参数、10_Verification 阈值与确定性：

- `hello.capabilities` 新增 `query:part_catalog`。
- 新增查询 `{"query":"part_catalog"}`（`Query::PartCatalog`，`name()=="part_catalog"`，只读，不改变状态、不产生事件/审计副作用）：返回
  `{"catalog":"builtin","count":13,"parts":[PartDef...]}`。`PartDef` 字段沿用核心内置目录：`id/name/category/dry_mass/size{xyz}/resources{...}/engine/break_force/stiffness/metadata`。UI（`pcw_ui`）以此作为零件事实唯一来源（视觉形状映射独立于核心目录；未知 def 使用通用兜底几何）。
- `Derived` 响应新增只读字段（旧客户端可忽略）：
  - `engine_active: bool`：最近一个 tick 推进域是否实际产生推力（FFRE 占位恒为 false）；
  - `thrust_n: f64`：最近一个 tick 实际推力大小（N；节流为 0 或推进剂耗尽时为 0）；
  - `mass_flow_kg_s: f64`：最近一个 tick 实际推进剂质量流率（kg/s；关闭时为 0）；
  - `thrust_to_weight: f64`：`thrust_n / (mass_kg * g0)`，`g0 = 9.80665`（`STANDARD_GRAVITY`）；
  - `vertical_speed_m_s: f64|null`：速度在中心天体径向（发射点向上）的分量；
  - `horizontal_speed_m_s: f64|null`：速度切向于中心天体径向的分量大小。
- 实现位置：`pcw-core/src/command.rs`（`Query::PartCatalog`）、`simulation.rs`（每 tick 起始清空推进诊断并实现目录查询）、`world.rs`（`Diagnostics` 追加 `thrust_n/mass_flow_kg_s/engine_active`，均 `#[serde(default)]`，不参与 `state_hash`/快照）、`domain/propulsion.rs`（`STANDARD_GRAVITY`，每 tick 写入诊断；FFRE 明确写 0/false）、`derived.rs`（汇总为 Derived 字段）。
- 测试：`crates/pcw-protocol/tests/protocol.rs::part_catalog_and_propulsion_derived_readonly_fields`（直接加载 `scenarios/rocket_first_flight.json`，核对目录字段、湿重 3060 kg、推力 60000 N、质量流率≈17.7342 kg/s、TWR≈2.0、垂直速度=静止/上升总速度、节流归零后推力/流率/active 归零）；`cargo test --workspace` 共 41 项通过；`pcw-headless verify` 保持 8/8。

### 只读扩展：原生载具格式、`craft_analysis` 与 `clearance_m`（2026-12-28）

本次扩展为 `pcw.craft/1` 原生载具桥接服务（`tools/pcwformats`）与 `__new__.xml` 基准提供核心事实来源，仍然**只读、增量、向后兼容**：不改变既有命令/查询语义、物理模型、零件参数、10_Verification 阈值与确定性，旧场景/旧客户端无需修改。

- `hello.capabilities` 新增 `query:craft_analysis`（保留 `query:part_catalog`）。
- `Query::PartCatalog` 目录追加 5 个原生 `PartDef`（总计 18 项；`docs/JNO_BRIDGE.md` 有完整参数表与标定推导）：
  - `capsule_mk2`（command）：dry 600 kg，size 2.0×2.0×2.9，propellant cap 1000 + power cap 3.6e6；
  - `fuel_tank_medium`（fuel）：dry 550 kg，size 2.0×2.0×3.5，propellant cap 6000；
  - `engine_chem_m2`（engine）：dry 780 kg，size 1.8×1.8×2.9，chemical `thrust_vac=156000` N、`isp_vac=253` s、`thrust_dir_body=(0,0,-1)`，metadata `precision=calibrated`；
  - `parachute_canister`（structure，role `parachute`）：dry 120 kg，size 0.7×0.7×0.35，被动质量 metadata `passive=true`；
  - `crew_member`（command，role `crew`）：dry 80 kg，size 0.4×0.4×0.9，metadata `render=false`、`role=crew`。
  - 核心目录中不出现任何外部格式类型名；JNO partType→原生 def 的映射仅在 `tools/pcwformats/jno/`。
- 新增只读查询 `Query::CraftAnalysis { entity }`（协议 `query` 名 `craft_analysis`，无状态副作用）：

请求（`pcw/1` JSON-lines）：

```json
{"protocol":"pcw/1","id":3,"source":"human:pcw_ui","payload":{"op":"query","query":{"query":"craft_analysis","entity":1}}}
```

对 `fixtures/crafts/new.pcwcraft.json` 内嵌场景（`scenarios/new_benchmark.scenario.json`）的响应：

```json
{
  "protocol": "pcw/1",
  "id": 3,
  "ok": true,
  "result": {
    "entity": 1,
    "part_count": 5,
    "wet_mass_kg": 11963.283861000002,
    "dry_mass_kg": 2504.8585680310002,
    "propellant_kg": 9458.425292969001,
    "propellant_capacity_kg": 9458.425292969001,
    "engine_count": 1,
    "total_thrust_vac_n": 156000.0,
    "isp_vac_s": 253.0,
    "twr_sea_level": 1.3296995296010623,
    "delta_v_vac_m_s": 3879.4453496857777
  }
}
```

字段语义（字段名固定）：

- `part_count`：装配零件数（`assembly.parts.len()`）。
- `wet_mass_kg`：**设计满载湿重** = 干重 + 各资源容量×密度（`capacity*density`），不随推进剂消耗变化；`dry_mass_kg` 为干重；`propellant_kg` 为当前剩余推进剂质量（随燃烧下降）；`propellant_capacity_kg` 为推进剂容量质量。
- `engine_count`：当前核心实际可驱动的发动机数（`Assembly::engine_mount_and_spec()` 只取首台发动机，故为 0 或 1；多发动机未实现，列入后续路线）；`total_thrust_vac_n` / `isp_vac_s` 为该生效发动机的真空推力与 Isp（无发动机为 0）。
- `twr_sea_level = total_thrust_vac_n / (wet_mass_kg * 9.80665)`；`delta_v_vac_m_s = isp_vac_s * 9.80665 * ln(wet_mass_kg / dry_mass_kg)`（仅在 `dry_mass_kg > 0` 且 `wet_mass_kg >= dry_mass_kg` 且 `isp_vac_s > 0` 时计算，否则为 0）。
- 错误：不存在的实体或非 `vessel` 实体返回 `invalid_argument`（消息分别含 `does not exist` / `is not a vessel`），不改变状态。
- 实现：`crates/pcw-core/src/command.rs`（`Query::CraftAnalysis`）、`simulation.rs::craft_analysis`、`crates/pcw-protocol/src/protocol.rs`（capability 与错误映射）。

- `Derived` 响应追加只读字段 `clearance_m: f64 | null`：
  - 语义：`altitude_m - contact_radius`；`contact_radius` 取实体 `tags.contact_radius`（字符串或数值，缺失/非法按 `0.0` 处理）；若实体无中心天体（`altitude_m` 为 `null`）则 `clearance_m` 也为 `null`。不改变 `altitude_m` 原语义。
  - 示例（发射台静止）：`"altitude_m": 5.723544269800186, "clearance_m": -1.9981349907993717e-10`；`contact_radius=2.0`、`altitude=2.0` 时 `clearance_m=0.0`。
  - 实现：`crates/pcw-core/src/derived.rs`；测试 `crates/pcw-protocol/tests/protocol.rs::derived_clearance_respects_contact_radius_tag`。
- 通用 per-placement 参数覆盖（场景 JSON，核心 `PartPlacement.overrides`）：`overrides` 为可选对象，字段全部 `#[serde(default)]`，旧场景缺省行为完全不变：
  ```json
  "overrides": {
    "dry_mass": 601.724646114,
    "size": {"x": 2.0, "y": 2.0, "z": 2.9},
    "resources": {"propellant": {"capacity": 3410.859375}},
    "engine": {"thrust_vac": 156000.0, "isp_vac": 253.0}
  }
  ```
  `resources` 可按资源名覆盖 `capacity`/`density`/`fill`；`engine` 可覆盖 `name`/`thrust_vac`/`isp_vac`/`propellant`/`thrust_dir_body`；非法值（负干重、非有限值、非正尺寸、非正 Isp、零推力方向等）在场景装配时报错。覆盖后的干重/尺寸/资源/发动机参与质量、质心、惯量与推进计算。测试：`builder.rs::placement_overrides_change_mass_inertia_and_engine`（含旧 JSON 无 overrides 反序列化）与 `native_benchmark_defs_are_present`。
- 协议测试汇总：`crates/pcw-protocol/tests/protocol.rs::native_catalog_entries_and_craft_analysis`（capabilities、5 个原生 def、无外部格式名称泄漏、`rocket_first_flight` 的 craft_analysis、燃烧后 propellant 下降而 wet 不变、未知/非 vessel 错误）与 `derived_clearance_respects_contact_radius_tag`。

### 权限与审计（实现细节）
- 全新会话仅授予 `read_only` + `control`（AI 默认）；`state_modify`、`config` 必须由人类显式授权。
- `GrantPermission` 仅 `human*` / `scenario*` 来源可调用；该命令不受 `config` 前置权限限制（否则新会话无法完成首次授权），但 AI 来源调用会被拒绝并记审计。
- 所有命令（允许或拒绝）写入审计日志：`source`、`action`、`tick`、`permission`、`allowed`、`detail`；拒绝时错误消息以 `PermissionDenied:` 映射为 `permission_denied`。
- 状态约束：`Configure` 仅 tick 0 允许（否则 `invalid_argument`）；`RecordStart` 仅 tick 0 允许；`RecordStop` 需有活动录制；`Replay` 需 `state_modify`；`LoadScenario` 需 `config` 且录制中拒绝；`Step` 为显式 tick 预算，暂停状态下仍可执行（暂停只影响实时墙钟步进）。
- 首个场景由人类通过启动参数 `--scenario` 提供；AI 未获 `config` 时不能 `LoadScenario`。

### 兼容策略（本文件维护）
- 主版本由协议名 `pcw/1` 固定，`protocol_version = 1`；协议名缺失/不匹配或 `hello.protocol_version` 不匹配 → `incompatible_protocol_version`，服务保持运行不崩溃。
- 次版本向后兼容：请求新增字段一律可选（serde default）；响应可新增字段；可新增错误码与通知类型；客户端应忽略未知字段与未知通知类型。
- 未知操作/命令/查询变体：结构化 `unsupported_operation` 错误（提示支持的变体），不改变引擎状态。
- 破坏性变更（移除/改变既有字段语义）必须提升主版本为 `pcw/2`；草案建议新旧主版本至少并存一个发布周期（待人工确认）。
- 兼容性测试：`crates/pcw-protocol/tests/protocol.rs` 中 `hello_and_version_negotiation`、`batch_unknown_ops_and_malformed_input` 覆盖握手/不兼容版本/未知操作/id 保留。

### C ABI 与绑定
- 头文件：`crates/pcw-protocol/include/pcw_protocol.h`；crate 产出 `rlib`、`cdylib`、`staticlib`。
- 导出：`pcw_protocol_version`、`pcw_protocol_name`、`pcw_create(scenario_json)`、`pcw_destroy`、`pcw_request`、`pcw_drain_events`（返回 JSON 数组字符串）、`pcw_last_error`、`pcw_string_free`。
- 空会话（`pcw_create(NULL)`）仅支持 `hello`，数据操作返回 `no_scenario_loaded`；无效场景 JSON 仍返回句柄，`pcw_last_error` 给出原因，`pcw_request` 返回 `no_scenario_loaded`；空句柄调用返回 `invalid_handle`。
- 不嵌入 CLR；外层（含 Python `tools/pcwtools` 辅助包）均通过协议/ABI 交互，核心仍为纯 Rust（仅 serde/serde_json）。

### 自主测试接口
- `pcw-verify`：`run_all()` 返回 `VerificationReport`，`write_report()` 写 Markdown/JSON；CLI：`pcw-headless verify [--out reports]`，退出码 0=全过、2=有未过项（AI 自测）。
- `tools/pcwtools`（可选，标准库 Python）：`verify` / `summary` / `export-scenarios` / `demo-client`。
- 第一次飞行 3D UI 的独立测试与冒烟：`py -m pytest pcw_ui/tests`（8 项，含无界面自动冒烟、实时时钟驱动暂停/倍率/重置、坐标/相机/拾取、QtQuick3D UI 冒烟）；`py -m pcw_ui.smoke --report reports\first_flight\auto_smoke.json`（无界面真实引擎 600 tick 验收）；`py -m pcw_ui --evidence-dir reports\first_flight`（脚本化截图/数据采集）。

### 部署与安全说明
- 请求中的 `source` 由调用方自报；本地单用户 IPC 进程内信任，若跨机/对外暴露需在其前增加认证层（不在本版本范围）。

---

## v2 核心引擎共享契约（2026-12-28，`pcw/1` 向后兼容增量）

本节是 v2 核心引擎/数据格式层的最终契约，**覆盖**上文第一次飞行扩展中关于 5 个原生零件旧标定值、单发动机限制、
无 `stage_plan`/飞控字段的过时描述；旧字段/旧命令/旧场景保持兼容。接口遵循任务书 §4 字段名，唯一新增的配置字段
是 `flight_control` 的积分项（`integral_time_constant_s` 默认 2.0、`integral_limit_rad_s` 默认 0.8，均可省略，旧场景缺省仍可加载）；
`stage_plan` 在载具/实体 JSON 中为**数组** `[StageDef, ...]`（不是 `{"stages":...}`）。

### 能力与特性发现
- `hello.capabilities` 追加：`command:activate_next_stage`、`command:set_attitude_target`、`query:stage_plan`
  （保留旧 `query:part_catalog`、`query:craft_analysis`、`query:capabilities` 等）。
- `{"op":"query","query":{"query":"capabilities"}}` 保留旧字段并新增：
  - `features`: `["native_craft_format","multi_engine","nozzle_model","stage_plan","flight_control","parachute_drag"]`
  - `domain_order`: `["flight_control","propulsion","orbit","atmosphere","ocean","ground","thermal","structure"]`
    （`flight_control` 在 `propulsion` 前协调同 tick：先执行 stage 动作/发动机激活，再算推力与飞控）。

### 新命令与事件示例
```json
// 请求：推进全局节流（stage_plan 下仍需 activate_next_stage 才点火）
{"protocol":"pcw/1","id":6,"source":"ai:agent","payload":{"op":"command","command":{"command":"send_input","entity":1,"throttle":1.0}}}
// 请求：激活下一级
{"protocol":"pcw/1","id":7,"source":"ai:agent","payload":{"op":"command","command":{"command":"activate_next_stage","entity":1}}}
// 响应 result：
{"changed":true,"completed":false,"current_stage":0,"next_stage":1,"entity":1,"skipped_actions":0,
 "actions":[{"type":"ignite_engines","parts":[3],"label":"点火 主发动机"}]}
// 请求：当地 ENU 姿态目标（az 自北向东，el 自地平线向上；frame 缺省 "local_enu"）
{"protocol":"pcw/1","id":10,"source":"ai:agent","payload":{"op":"command","command":{"command":"set_attitude_target","entity":1,"frame":"local_enu","azimuth_deg":90.0,"elevation_deg":60.0,"roll_deg":0.0}}}
```
- `StageActivated`：`{"stage":0,"name":"第一级","actions":[...],"skipped_actions":0}`
- `EngineIgnition`（每个实际推力从 0 变正的发动机 uid 一条）：
  `{"uid":3,"engine":"Chem-M2","kind":"chemical","thrust_n":...,"mdot_kg_s":...,"chamber_pressure_pa":...,"exit_pressure_pa":...,"ambient_pressure_pa":...}`
- `EngineCutoff`：`{"uid":3,"engine":"Chem-M2","kind":"chemical","reason":"throttle_or_shutdown|stage_shutdown|propellant_depleted"}`
- `ParachuteDeployed`：`{"uid":1,"canopy_area_m2":60.0,"drag_coefficient":1.4}`
- `StageActionSkipped`（预留 `jettison`）：`{"stage":<index>,"action":"jettison","reason":"not_implemented"}`；
  结果 `skipped_actions` 计数 +1，不伪造分离，不改变实体/零件数。
- `StagePlanCompleted`：`{"completed":true,"stages":2}`。

事件通知沿用既有信封：`{"notification":"event","protocol":"pcw/1","event":{"id":...,"tick":...,"kind":"...","message":"...","data":{...}}}`。

### `stage_plan` 查询、状态机与幂等
- `{"query":"stage_plan","entity":1}` 返回：
```json
{"entity":1,"has_plan":true,"current_stage":-1,"next_stage":0,"completed":false,
 "stages":[{"index":0,"name":"第一级","actions":[{"type":"ignite_engines","parts":[3],"label":"..."}]},
           {"index":1,"name":"第二级","actions":[{"type":"shutdown_engines","parts":[3],"label":"..."},
                                                 {"type":"deploy_parachute","parts":[1],"label":"..."}]}]}
```
- 有 `stage_plan` 时所有发动机初始 `active=false`，按 `activate_next_stage` 顺序执行动作；`ignite_engines` 可幂等重复，
  已在产生推力的发动机关机才发 `EngineCutoff`；`shutdown_engines` 后该发动机不再响应 throttle，直到再次点火。
  `throttle=0` 只是零推力，不改变 `active`。
- 幂等：计划完成后再次 `activate_next_stage` 返回 `changed:false, completed:true, current_stage:<last>, next_stage:null`，
  不重复发任何事件；同一级内重复命令不重复推进 `current_stage`。
- 无 `stage_plan` 的旧场景：`activate_next_stage` 返回 `changed:false, completed:true, message` 含 `legacy`
  说明（no-op），发动机继续由 throttle 直接驱动；`stage_plan` 查询返回 `has_plan:false, current_stage:-1, next_stage:null`。
- 运行时 `Derived.current_stage/next_stage` 与 `Query::StagePlan` 和 Stage 命令返回同一份状态机数据；
  `stage_plan` 执行完 `shutdown_engines`/`ignite_engines` 后在响应返回前同步刷新 `Derived`（无需额外 tick 即可读到推力=0/active 变化）。

### `PartCatalog.property_schema` 与原生参数
- `Query::PartCatalog` 仅 5 个原生件（`capsule_mk2`、`crew_member`、`parachute_canister`、`fuel_tank_medium`、`engine_chem_m2`）
  带只读 `property_schema`（数组，字段：`key/label/group/unit/kind/value/editable/advanced/options`；
  `kind ∈ number|integer|boolean|string|enum|resource`，`editable` 恒 false；无外部格式名称）。
- 新原生参数（v2，取代上文 v1 标定值）：
  - `capsule_mk2`：干重 950 kg，仅 `power` 资源（容量 3.6e6 W·s，密度 0，无质量），无推进剂；
  - `crew_member`：干重 80 kg，`metadata.render="false"`；
  - `parachute_canister`：干重 65 kg，伞 `canopy_area_m2=60.0`、`drag_coefficient=1.4`；
  - `fuel_tank_medium`：干重 420 kg，`kerolox` 容量 6400 kg、密度 1.0、fill 1；
  - `engine_chem_m2`：干重 560 kg，`thrust_vac=130000 N`、`isp_vac=290 s`、`propellant/propellant_kind="kerolox"`、
    `nozzle_area_ratio=8.0`、`chamber_pressure_pa=4320826.0`、`nozzle_exit_radius_m=0.17`、`design_altitude_m=2800.0`、
    `gamma=1.2`、`min_throttle=0.4`、`throttle_response_time_s=0.12`、`gimbal_max_deg=8.0`、
    `gimbal_max_rate_deg_s=20.0`、`gimbal_response_time_s=0.08`、`thrust_dir_body=(0,0,-1)`；`PartDef.nozzle_exit_radius_m=0.17` 顶层同步暴露。
- 旧 `engine_chem_m`（60 kN/345 s，无喷嘴参数）保持目录兼容，`has_nozzle_model()=false`，走旧模型：
  海平面推力=真空推力、无摆管。核心仍保留 `PartPlacement.overrides` 反序列化兼容，但 v2 编译产物不再含 per-instance 凑数覆盖。
- 喷口半径说明：任务书建议 `r_exit=0.45–0.60 m` 与 130 kN/290 s/海平面 TWR 1.45–1.55 物理不能同时成立；
  物理自洽取 `r_exit=0.17 m`（`Ae=0.090792 m²`）。UI 必须读 `PartDef.nozzle_exit_radius_m`/`Derived.engines[].exit_radius_m`，不得写死 0.55。

### `CraftAnalysis` 增量字段与口径
旧字段全部保留（`part_count/wet_mass_kg/dry_mass_kg/propellant_kg/propellant_capacity_kg/engine_count/total_thrust_vac_n/isp_vac_s/twr_sea_level/delta_v_vac_m_s`），新增：
- `total_thrust_sl_n`、`isp_sl_s`：用与实时推进域同一套喷口函数在 `environment.sea_level_pressure_pa` 下计算；
  `engine_count` 为所有 engine 零件数（可 >1）；总推力为全部发动机之和；`isp_sl = total_thrust_sl / (total_mdot*g0)`。
- `parts[]`：逐件 `{uid, def, dry_mass_kg, propellant_capacity_kg, propellant_mass_kg, wet_mass_kg}`；
  `stages[]`：逐级 `{index, name, part_count, engine_count, propellant_kg, wet_mass_kg, dry_mass_kg, thrust_vac_n, thrust_sl_n, isp_vac_s, isp_sl_s, twr_sl, delta_v_vac_m_s, burn_time_s}`。
- `environment`：`{body, surface_gravity_m_s2, sea_level_pressure_pa}`。
- **TWR 口径**：`twr_sea_level`/`twr_sl` 分母用标准重力 `g0=9.80665`；`environment.surface_gravity_m_s2` 为当前发射点/中心天体重力
  `μ/r²≈9.82025`（默认发射台），两者不同是定义差异；`Δv = isp_vac·g0·ln(wet/dry)`，`burn_time = propellant/(thrust_vac/(isp_vac·g0))`。
- **Stage 质量规则（当前限制）**：无多刚体分离时，全部推进剂归入最早点火级计算 `propellant/thrust/isp/twr/dv/burn_time`；
  后续级 `propellant=0`、`engine_count=0`、对应性能为 0，`dry_mass=wet_mass=整箭干重`，`part_count` 为归属零件数。
  下一轮多刚体分离后改为逐级独立质量预算（见 `12_OpenItems.md`）。

### `Derived` 增量字段（UI 只读消费，禁止自行推导）
- `ambient_pressure_pa`：按实体质心高度和场景大气模型计算的静压；超出大气顶层为 0.0（不是 null）；地面发射台因 COM 高度
  `contact_radius=4.864 m` 实测约 101267.03 Pa，而 `CraftAnalysis.environment.sea_level_pressure_pa=101325.0`。
- `attitude_target`：`{frame:"local_enu", azimuth_deg, elevation_deg, roll_deg, quat_body_to_frame:[w,x,y,z]}`；
  未启用飞控为 null。`attitude_error_deg`：最短弧误差角度（°）；未启用飞控为 null。
- `actuators`：`{gimbal_pitch_deg, gimbal_yaw_deg, gimbal_saturated, rcs_saturated}`（无飞控为 null）。
- `engines[]`：逐发动机 `{uid, active, throttle, thrust_n, mass_flow_kg_s, chamber_pressure_pa, exit_pressure_pa,
  ambient_pressure_pa, area_ratio, exit_radius_m, exit_velocity_m_s, design_altitude_m, propellant_kind,
  gimbal_pitch_deg, gimbal_yaw_deg, gimbal_saturated}`。
  - `thrust_n` 为**环境推力** `F(p_a)=mdot·v_e+(p_e-p_a)·A_e`（无喷嘴旧引擎为 `throttle*thrust_vac`）；
  - `active`：有 `stage_plan` 时为点火状态 `active`（throttle=0 仍可为 true），旧场景为是否在产生推力；
  - `exit_pressure_pa` 满油门为 `p_e`（节流时随腔压变化），停机/未点火可为 0（尚无运行历史）；`chamber_pressure_pa` 同理；
  - `exit_velocity_m_s` 对喷嘴引擎是喷口出口速度 `v_e=(F_vac-p_e·A_e)/mdot=2699.1587 m/s`（**不是** `Isp_vac·g0=2843.93`），
    旧无喷嘴引擎退化为 `isp_vac·g0`；`ambient_pressure_pa` 为实时的全场环境压强（同一值出现在每个 engine 条目中）；
  - `area_ratio`/`exit_radius_m`/`design_altitude_m` 来自该发动机规格，无喷嘴旧引擎为 0/0/0；
  - `propellant_kind` 为推进剂/燃料类别标签（`kerolox`；旧引擎无标签时为 `"other"`）。
- `parachutes[]`：`{uid, deployed, canopy_area_m2, drag_coefficient}`；阻力 `F_d=0.5·ρ·v_rel²·Cd·A_canopy` 作用于质心（COM），
  真空几乎为零；落地后保持 deployed，重置场景恢复未展开。
- `current_stage`/`next_stage`：状态机当前/下一级（未开始 `-1`/`0`，完成后 last/`null`；无计划 `-1`/`null`）。
- 顶层 `engine_active/thrust_n/mass_flow_kg_s/thrust_to_weight` 仍为所有发动机汇总（`thrust_to_weight` 用 `g0=9.80665`）；
  `Derived.engines[].thrust_n` 为单台值。

### 飞控/气动配置与兼容
- `domains.flight_control` 配置字段见 `reports/core/flight_control.md` §1；v2 引擎新增积分项
  `integral_time_constant_s`（默认 2.0）与 `integral_limit_rad_s`（默认 0.8），`serde(default)` 可省略。
- `domains.atmosphere.aero_model`：缺省 `"legacy"`（旧行为、无气动力矩）；`"full"` 启用逐件 CP/法向力/气动阻尼；
  `sea_level_pressure_pa` 缺省 101325.0；压力高度 `p(h)=p0·exp(-h/H)`，`h>=top_altitude` 为 0，`h<=0` 为 `p0`。
- 新旧兼容：旧场景不配置 `flight_control` 时 `SetAttitudeTarget` 返回 `invalid_argument`（消息含 `not enabled`），
  `Derived.attitude_target/attitude_error_deg/actuators` 为 null；`Derived.engines/parachutes` 仍返回数组（旧场景可为 1 台/空）。
  旧场景 `engine_chem_m` 与新喷嘴引擎共存；旧 `rocket_first_flight.json` 等行为/测试不变。
- 地面锁定默认 `allow_ground_rotation=false`：`landed` 或高度≤0.05 m 或接触间隙≤0.05 m 时不旋转，但可预先设置目标；
  起飞离地后飞控接管。设为 true 时 RCS 可在地面旋转（测试覆盖）。
- 姿态目标校验：`elevation_deg ∈ [-90,90]`、`roll_deg ∈ [-180,180]`、`azimuth_deg` 有限（自动归一化）、
  `frame` 仅支持缺省/`"local_enu"`，非法返回 `invalid_argument`。
- 录制/回放：`activate_next_stage`、`set_attitude_target`、`SendInput` 与阶段/发动机/伞事件纳入现有 `pcw/1` 录制/回放及
  `state_hash`/`events_hash` 校验（`Step` 为流控命令，不单独写入录制，回放按 tick 推进）；`protocol.rs::v2_shared_contract_protocol_and_recording_replay` 覆盖。
- 多刚体 `jettison` 物理分离、RCS 推进剂消耗、反作用轮独立建模、多级独立质量分配、大气随天体自转共转帧为已知下一轮路线，
  见 `12_OpenItems.md`；当前 JNO 编译场景 `Earth_FRAME.rotation_rate=0.0` 以避免旧地面/大气状态速度语义冲突。
- 共享驱动层新增物理公式统一入口：`domain/propulsion.rs` 的喷口等熵解/`operating_point` 同时服务 `CraftAnalysis`、实时
  `EngineRuntimeState`/`Derived` 与事件；禁止在其它模块复制第二套推力/流量公式。
---

## v3 核心引擎共享契约（2026-12-29，`pcw/1` 向后兼容增量）

> 本节为 v3 唯一契约补充；所有新增字段/命令/事件均为**加法向后兼容**，旧场景缺省走 legacy 行为。
> 质量预算、参数默认值、7 类地面实测与喷管/摆管数据见 `reports/core/{ground_collision.md,flight_control.md,engine_nozzle.md,benchmark.md}`。

### 能力发现（hello/capabilities 新增字符串）
`hello.result.capabilities` 与 `query capabilities` 追加：
`ground:rigid_body`、`derived:gimbal_geometry`、`data:attachment_nodes`、`data:craft_connections`、`service:craft-serve`。
旧客户端可忽略未知能力字符串；协议名仍为 `pcw/1`，`protocol_version=1`，无破坏性变更。

### 地面域配置（`domains.ground`，全部 `serde(default)`）
- 模式：`collision_model: "legacy" | "rigid_body"`，默认 `"legacy"`（旧场景完全不变）；rigid 推荐配置
  `collision_model:"rigid_body", friction_mu:0.3, static_friction_mu:null→0.3, dynamic_friction_mu:null→0.24,
  contact_restitution:0.05, restitution_velocity_threshold_m_s:0.5, contact_tolerance_m:0.01,
  contact_slop_m:0.002, position_correction_fraction:1.0, max_contact_iterations:16,
  impact_event_threshold_m_s:0.6, rigid_crash_speed_m_s:12.0, stable_landed_ticks:20,
  stable_linear_speed_m_s:1.0, stable_min_contacts:3, stable_angular_speed_rad_s:0.35,
  contact_release_ticks:3, static_friction_speed_m_s:0.05, clamp_capture_m:0.01,
  clamp_release_twr:1.02, structural_load_duration_s:0.03`。
- `friction_mu`/`free_fall` 等旧字段保留；unknown `collision_model` 或非法数值在初始化返回配置错误。
- `allow_ground_rotation` 在 rigid 模式下不再硬编码地面锁定：`ground_locked = launch_clamp`（物理压紧 tag）；
  该字段仅影响 legacy 地面锁定（旧场景兼容）。

### 新事件与语义（rigid body）
- `GroundContact`（`source:"ground"`，每个新接触 episode 一次；首次发射台压紧不发）data：
  `body, impact_speed_m_s, normal_impact_speed_m_s, contact_count, max_normal_impulse_n_s,
  total_normal_impulse_n_s, crashed, speed_m_s, normal_impact_speed, radial_impact_speed_m_s, points[]`；
  `points[]`: `position_body_frame_m, normal_body_frame, penetration_m, normal_impulse_n_s,
  tangent_impulse_n_s, tangent_impulse_body_n_s, normal_approach_speed_m_s`。
- `GroundImpact`：法向撞击 ≥ `impact_event_threshold_m_s` 或 `crashed` 时为 `GroundContact` 子事件，
  `causal_parent = GroundContact.id`，data 同接触事件。
- `Landed`：≥3 接触点、线速度≤1 m/s、角速度≤0.35 rad/s 持续 20 tick（1 s）发一次；data：
  `body, speed_m_s, angular_speed_rad_s, tilt_deg, contact_count, altitude_m`；持续接触不重复发。
- `Liftoff`：支撑阶段后连续 3 tick 无接触才发；data：`body, speed_m_s, altitude_m, airborne_ticks`。
- 发射台压紧：仅 tick≤1 且初始 clearance≤`clamp_capture_m`（≥ -10×）且低速时捕捉；静置期间不发
  `GroundContact/GroundImpact/Landed`；推力 > 当地重量×`clamp_release_twr` 释放，释放当 tick 进入自由接触求解。
- 撞击速度 ≥ `rigid_crash_speed_m_s`（实体 tag `crash_speed` 可覆盖）或已有 `crashed` tag 时：
  置 tag `crashed=true`（不可清除、残骸继承）；`crashed`/`structure_failed` 实体飞控与推进失能
  （`control_authority=false`、摆角/RCS/误差/积分归零、后续油门或点火 `thrust_n=0`）。
- 实体 tags：每 tick 写 `in_ground_contact`，压紧期写 `launch_clamp`；`scenario` 为 rigid 实体写
  `ground_collision_model="rigid_body"`。
- 事件示例：

```json
{"id": 1, "kind": "GroundContact", "entity": 1, "tick": 2, "source": "ground",
 "data": {"body": "Earth", "impact_speed_m_s": 0.981996, "normal_impact_speed_m_s": 0.981996,
          "contact_count": 9, "max_normal_impulse_n_s": 8738.538,
          "total_normal_impulse_n_s": 8738.538, "crashed": false,
          "points": [{"normal_body_frame": [0, 0, -1], "penetration_m": 0.009101,
                      "normal_impulse_n_s": 8738.538, "normal_approach_speed_m_s": 0.981996}]}}
{"id": 2, "kind": "GroundImpact", "entity": 1, "tick": 2, "causal_parent": 1, "data": {"…同上…": "…"}}
{"id": 3, "kind": "Landed", "entity": 1, "tick": 21,
 "data": {"speed_m_s": 7.87e-20, "angular_speed_rad_s": 1.59e-20, "tilt_deg": 0.0,
          "contact_count": 9, "altitude_m": 4.862469, "body": "Earth"}}
{"id": 5, "kind": "Liftoff", "entity": 1, "tick": 11,
 "data": {"body": "Earth", "speed_m_s": 0.363, "altitude_m": 4.933, "airborne_ticks": 3}}
```

### `Derived` 新增字段
- 顶层：`crashed: bool`、`structure_failed: bool`、`control_authority: bool`、`ground_contact: bool`、
  `ground_contact_count: int`、`launch_clamp: bool`、`ground_clearance_m: f64|null`（rigid 采样点真实最小
  带符号间隙，稳态 -0.002 m；legacy 可为 null）。旧 `landed`、`clearance_m` 保留，`clearance_m` 仍是
  `altitude - 标称 contact_radius` 旧口径。
- `parachutes[]`：`{uid, deployed, canopy_area_m2, drag_coefficient, loaded}`；`loaded = deployed && !grounded`，
  rigid 下 `grounded = landed || in_ground_contact || launch_clamp`，接地后伞阻力卸载。
- `engines[]` 新增 body 轴系向量（数组 `[x,y,z]`）：
  - `gimbal_pivot_local_m`：摆管枢轴（= `CraftAnalysis.parts[].position_m`，装配 COM 相对位置）；
  - `nozzle_exit_local_m`：`pivot + R_x(pitch)·R_y(yaw)·(0,0,size.z/2)`；
  - `thrust_dir_body`：单位推力方向，静态 `(0,0,-1)`；`exhaust_dir_body = -thrust_dir_body`。
  旋转顺序固定 `R_x(pitch)·R_y(yaw)`（`propulsion::gimbal_dir` 为飞控/Derived 唯一实现）。
  未点火或 `thrust_n<=0` 时几何返回零摆角静态值且不产生摆管力矩；`gimbal_pitch_deg/gimbal_yaw_deg` 保留原值。

### `PartCatalog` / 数据模型新增字段
- `PartDef.attachment_nodes[]`：`{id, position_m:[x,y,z], normal:[x,y,z], radius_m, interface_type, accepts:[...]}`。
  普通件 `top`(z=-hz, -Z, stack) / `bottom`(z=+hz, +Z, stack)；`capsule_mk2` 额外 `interior`
  (位置 0, -Z, `interior`, accepts `["interior"]`)；crew 类只有 `mount`(位置 0, +Z, `interior`)。
- `PartCatalog.property_schema` 首项新增 `fill`（label `填充比例`, kind number, 0..1, step 0.05,
  `editable:true`）；其余字段保持 `editable:false`。
- craft `parts[]` 可选新增 `parent_node`（父件节点 id）与 `attach_node`（自身节点 id）；`parent` 仍为父 uid；
  `uid` 允许非数组下标但必须唯一非负；顶层可选 `connections[]`：
  `{parent_uid, parent_node, child_uid, child_node, type: "stack"|"interior"}`，每个非根 part 一条。
- `CraftAnalysis.parts[]` 新增 `name, category, position_m:[x,y,z]（装配 COM 相对体轴坐标）,
  attach_parent, attach_node（父节点 id）, attach_self_node, attach_children:[uid...]`；既有字段保留。
  `wet_mass_kg = dry_mass_kg + 实际 propellant_kg`，stages 的 propellant/wet/delta-v 按实际装填量计算；
  满箱默认结果与 v2 一致。
- 载荷折算契约：rigid 接触冲量 Δv 经 `m·Δv / max(dt, structural_load_duration_s)` 进入结构载荷累计；
  该窗口是接触载荷平滑工程假设（默认 0.03 s，dt=0.05 时有效 0.05 s），未改变任何物理常数或关节阈值。

### `craft-serve` 载具编辑服务（`pcw-headless craft-serve`）
- 启动：`pcw-headless craft-serve [--craft <path>] [--script <file.jsonl>]`；stdin/stdout JSON-Lines，
  可交互或脚本；stdout 仅返回 JSON 行，错误日志走 stderr；`close`/`quit` 返回 `closing:true` 后结束。
- 请求：`{"id": <any>, "op": "<name>", ...}`；成功响应：
  `{"id", "ok":true, "revision", "craft", "analysis", "validation":{"errors":[],"warnings":[...]},
  "can_undo", "can_redo", (save: "path"), (close: "closing":true)}`；
  失败响应：`{"id", "ok":false, "revision", "error":{"code", "message"}}`，失败不改状态/版本/历史。
- 操作：`open`（`path` 或完整 package/裸 `craft`）、`get_state`、`add_part`（`def`, `attach_to?`,
  `property_overrides?`, `as_root?`, `replace_root?`）、`move_part`（`uid`, `attach_to`）、
  `remove_part`（`uid`, `cascade?`）、`set_property`（`uid,key,value`）、`set_stage_plan`（`stage_plan`）、
  `undo`、`redo`（深度 100，均 revision+1）、`save`（可选 `path`，无则用记忆路径）、
  `save_as`（`path`）、`close`/`quit`。`open` revision 重置 0，`save` 不改 revision。
- 错误码：`invalid_json, invalid_request, invalid_craft, invalid_def, not_found, no_craft,
  node_not_found, node_occupied, incompatible_interface, root_exists, cannot_move_root,
  cannot_remove_root, has_children, cycle, property_not_found, property_not_editable, invalid_value,
  stage_plan_invalid, validation_error, no_path, nothing_to_undo, nothing_to_redo, io_error, unknown_op`。
- 请求/响应示例：

```json
{"id": 3, "op": "add_part", "def": "crew_member", "attach_to": {"uid": 0, "node": "interior"}}
{"id": 3, "ok": true, "revision": 2, "can_undo": true, "can_redo": false,
 "craft": {"parts": [{"uid": 0, "...": "..."}, {"uid": 4, "def": "crew_member",
   "parent": 0, "parent_node": "interior", "attach_node": "mount", "render": false, "fill": 1.0}]},
 "analysis": {"wet_mass_kg": 8475.0, "…": "…"}, "validation": {"errors": [], "warnings": []}}
{"id": 4, "op": "add_part", "def": "fuel_tank_medium", "attach_to": {"uid": 2, "node": "bottom"}}
{"id": 4, "ok": false, "revision": 2, "error": {"code": "node_occupied", "message": "node 'bottom' on uid 2 is already occupied"}}
```

- `analysis` 每次变更都走与运行时相同的 `Simulation::new + Simulation::craft_analysis(1)`；实测运行时
  `serve` 对保存包内 scenario 的 `craft_analysis` 与 craft-serve 返回逐字段一致。
- 约束：`move_part` 的子树位置按 identity 子旋转平移（当前旋转均为 identity）；`save` 在 Windows 用
  `.tmp + remove_file + rename` 非严格原子替换；`open` 支持多根离散包但新增 root 需 `replace_root:true`。

### v3 兼容性与未决
- 旧 `scenarios/rocket_first_flight.json` 等未配置 `flight_control`/`rigid_body` 的场景行为与事件语义不变；
  v2 测试 11 项、协议测试全部保留通过。
- 依赖方（UI）只读 `Derived`/`CraftAnalysis`/`PartCatalog`/craft-serve 字段，不得自行推导摆管几何、接触或质量；
  `refresh` 后以 craft-serve `analysis` 与运行时 `CraftAnalysis` 为权威。
- 遗留边界（详见 `12_OpenItems.md`）：单点/样本碰撞几何非解析连续碰撞检测、结构载荷 0.03 s 平滑假设、
  `move_part` 非单位子旋转、Windows 保存原子性、外部 JNO 节点回退仅桥接用途。
